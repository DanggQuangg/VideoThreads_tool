from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import sync_playwright

from .files import write_atomic

DOM = Path(__file__).with_name("dom.js").read_text(encoding="utf-8")
THREAD_HOSTS = {"threads.com", "www.threads.com", "threads.net", "www.threads.net"}
POST_PATH = re.compile(r"/(?:@[\w.-]+/)?post/([\w-]+)/?")
SCALE = {"k": 1000, "n": 1000, "m": 1000000, "tr": 1000000, "b": 1000000000, "tỷ": 1000000000}
COMPACT_COUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(tr|tỷ|[kmbn])", re.IGNORECASE)
METRICS = {
    "likes": ("like_count",), "replies": ("direct_reply_count", "reply_count"),
    "reposts": ("repost_count",), "quotes": ("quote_count",),
    "shares": ("reshare_count", "share_count"), "views": ("view_count", "play_count"),
}


def post_code(url: str) -> str | None:
    parts = urlsplit(url)
    match = POST_PATH.fullmatch(parts.path)
    if parts.scheme == "https" and parts.hostname in THREAD_HOSTS and match:
        return match.group(1)
    return None


def number(value) -> int | None:
    if type(value) is int:
        return value if value >= 0 else None
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", "", value).lower()
    if match := COMPACT_COUNT.fullmatch(text):
        return int(Decimal(match[1].replace(",", ".")) * SCALE[match[2]])
    if re.fullmatch(r"\d+|\d{1,3}(?:[.,]\d{3})+", text):
        return int(text.replace(",", "").replace(".", ""))
    return None


def warn(message: str) -> None:
    print(f"Cảnh báo: {message}", file=sys.stderr, flush=True)


def entry_from_dom(row: dict) -> dict:
    metrics = {key: number(row["metrics"].get(key)) for key in METRICS}
    return {
        "code": row["code"], "url": row["url"], "created_at": row["created_at"], "text": row["text"],
        "author": {"username": row["username"], "name": row.get("name") or row["username"],
                   "avatar_url": row.get("avatar") or None, "avatar_path": None},
        "images": [{"url": url, "path": None} for url in row["images"]],
        "metrics": metrics,
        "metrics_approximate": [key for key, raw in row["metrics"].items()
                                if metrics.get(key) is not None and COMPACT_COUNT.fullmatch(raw.strip())],
    }


def posts_from_payloads(payloads):
    decoder = json.JSONDecoder()
    for source in payloads:
        if "text_post_app_info" not in source:
            continue
        data = source.lstrip().removeprefix("for (;;);")
        while data.strip():
            data = data.lstrip()
            try:
                node, end = decoder.raw_decode(data)
            except ValueError:
                break
            data = data[end:]
            stack = [node]
            while stack:
                item = stack.pop()
                if isinstance(item, dict):
                    if isinstance(item.get("code"), str) and isinstance(item.get("user"), dict) and isinstance(
                        item.get("text_post_app_info"), dict
                    ):
                        yield item
                    stack.extend(item.values())
                elif isinstance(item, list):
                    stack.extend(item)


def as_id(value) -> str:
    return str(value or "").split("_", 1)[0]


def apply_structured(entry: dict, raw: dict) -> None:
    user, info = raw["user"], raw["text_post_app_info"]
    caption = raw.get("caption") or {}
    if isinstance(caption, dict) and isinstance(caption.get("text"), str) and caption["text"].strip():
        entry["text"] = caption["text"].strip()
    entry["author"].update({
        key: value for key, value in {
            "username": user.get("username"), "name": user.get("full_name"),
            "avatar_url": user.get("profile_pic_url"),
        }.items() if isinstance(value, str) and value
    })
    if taken_at := number(raw.get("taken_at")):
        try:
            entry["created_at"] = datetime.fromtimestamp(taken_at, timezone.utc).isoformat()
        except (ValueError, OverflowError, OSError):
            pass
    for field, keys in METRICS.items():
        if field in {"likes", "views"} and raw.get("like_and_view_counts_disabled"):
            if entry["metrics"][field] == 0:
                entry["metrics"][field] = None
            continue
        for key in keys:
            value = number(raw.get(key) if raw.get(key) is not None else info.get(key))
            if value is not None:
                entry["metrics"][field] = value
                if field in entry["metrics_approximate"]:
                    entry["metrics_approximate"].remove(field)
                break
    urls = []
    for media in raw.get("carousel_media") or [raw]:
        if not isinstance(media, dict) or media.get("video_versions") or media.get("media_type") == 2:
            continue
        images = (media.get("image_versions2") or {}).get("candidates") or []
        image = next((item["url"] for item in images if isinstance(item, dict) and item.get("url")), None)
        if image:
            urls.append(image)
    if urls:
        entry["images"] = [{"url": url, "path": None} for url in dict.fromkeys(urls)]


def apply_metadata(post: dict, meta: dict, code: str) -> None:
    if post_code(meta.get("url") or "") != code:
        return
    identity = re.fullmatch(r"(.+?)\s+\(@([\w.-]+)\)\s+(?:on|trên) Threads", meta.get("title") or "")
    if identity and identity[2].casefold() == post["author"]["username"].casefold():
        post["author"]["name"] = identity[1]
    if not post["text"] and meta.get("description"):
        post["text"] = meta["description"].strip()
    image = meta.get("image")
    if image and re.search(r"/[^/]+-19/", urlsplit(image).path):
        post["author"]["avatar_url"] = post["author"]["avatar_url"] or image
    elif image and post["author"]["avatar_url"] != image and not post["images"]:
        if re.search(r"/t51\.\d+-15/", urlsplit(image).path):
            post["images"] = [{"url": image, "path": None}]


def image_host(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and any(host == base or host.endswith("." + base)
                                           for base in ("cdninstagram.com", "fbcdn.net", "fbsbx.com"))


def save_entry_images(context, entries: list[dict], destination: Path) -> None:
    assets = destination.with_name(destination.stem + "-assets")
    cached = {}

    def download(url: str | None) -> str | None:
        if not url or not image_host(url):
            return None
        if url in cached:
            return cached[url]
        saved = None
        try:
            response = context.request.get(url, timeout=12000, max_redirects=0)
            try:
                if response.ok and response.headers.get("content-type", "").startswith("image/"):
                    data = response.body()
                    if len(data) <= 24 * 1024 * 1024:
                        with Image.open(io.BytesIO(data)) as image:
                            extension = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp",
                                         "GIF": "gif", "AVIF": "avif"}.get(image.format)
                            image.verify()
                        if extension:
                            asset = assets / f"{sha256(data).hexdigest()}.{extension}"
                            if not asset.is_file():
                                write_atomic(asset, data)
                            saved = asset.relative_to(destination.parent).as_posix()
            finally:
                response.dispose()
        except (BrowserError, OSError, ValueError, Image.DecompressionBombError):
            pass
        if not saved:
            warn(f"không tải được một ảnh từ {urlsplit(url).hostname}. URL ảnh vẫn được ghi vào JSON.")
        cached[url] = saved
        return saved

    for entry in entries:
        author = entry["author"]
        author["avatar_path"] = download(author["avatar_url"])
        for image in entry["images"]:
            image["path"] = download(image["url"])


def collect(url: str, destination: Path, top: int, scrolls: int,
            storage_state: Path | None, headed: bool) -> None:
    code = post_code(url)
    if not code:
        raise ValueError("Cần URL HTTPS của một bài Threads, dạng https://www.threads.com/@user/post/ABC123.")
    if destination.suffix.lower() != ".json":
        raise ValueError("--json cần có đuôi .json.")
    if storage_state and destination.resolve() == storage_state.resolve():
        raise ValueError("--json và --storage-state cần trỏ tới hai tệp khác nhau.")
    url = url.split("?", 1)[0].split("#", 1)[0]
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=not headed)
            context = browser.new_context(locale="en-US", viewport={"width": 1200, "height": 1050},
                                          storage_state=str(storage_state) if storage_state else None)
            page = context.new_page()
            responses = []

            def listen(response):
                parts = urlsplit(response.url)
                if parts.hostname in THREAD_HOSTS and response.ok and "/api/" in parts.path:
                    responses.append(response)

            page.on("response", listen)
            response = page.goto(url, wait_until="domcontentloaded", timeout=35000)
            if response is not None and response.status >= 400:
                raise RuntimeError(f"Threads trả HTTP {response.status}. Kiểm tra URL hoặc quyền xem bài.")
            try:
                page.wait_for_function(
                    """code => [...document.querySelectorAll('a[href*="/post/"] time')].some(time =>
                        time.closest('a').pathname.split('/').includes(code) &&
                        time.closest('[data-pressable-container], article, [role="article"]')
                            ?.getClientRects().length)""",
                    arg=code, timeout=12000,
                )
            except BrowserTimeout:
                pass
            snapshot = page.evaluate(DOM, {"code": code})
            meta = snapshot["meta"]
            final_url = page.url
            if post_code(final_url) != code and post_code(meta["url"]) != code:
                raise RuntimeError("Threads đã chuyển hướng khỏi bài viết. Hãy kiểm tra URL hoặc dùng --storage-state.")
            row = snapshot["post"]
            if row is None:
                if post_code(meta["url"]) != code or not (meta["description"] or meta["image"]):
                    raise RuntimeError("Không đọc được bài Threads. Kiểm tra quyền xem hoặc dùng --storage-state.")
                handle = re.search(r"/@([\w.-]+)/", urlsplit(meta["url"]).path)
                row = {"code": code, "url": meta["url"], "username": handle[1] if handle else "",
                       "created_at": None, "text": "", "images": [], "metrics": {}}
                warn("chỉ đọc được thông tin xem trước của bài. Bản xem trước có thể thiếu dữ liệu.")
            post = entry_from_dom(row)
            apply_metadata(post, meta, code)
            comments = {}
            attempts = 0
            if top and snapshot["post"]:
                empty_rounds = 0
                while True:
                    before = len(comments)
                    for comment in snapshot["comments"]:
                        if comment["code"] != code and (comment["text"] or comment["images"]):
                            comments[comment["code"]] = entry_from_dom(comment)
                    if attempts and before == len(comments):
                        empty_rounds += 1
                    else:
                        empty_rounds = 0
                    if attempts >= scrolls or empty_rounds >= 2 or post["metrics"]["replies"] == 0:
                        break
                    position = page.evaluate(DOM, {"code": code, "scroll": True})
                    if position:
                        page.mouse.move(position["x"], position["y"])
                        page.mouse.wheel(0, 1000)
                    page.wait_for_timeout(1300)
                    attempts += 1
                    snapshot = page.evaluate(DOM, {"code": code})

            payloads = page.locator('script[type="application/json"]').evaluate_all(
                "nodes => nodes.map(node => node.textContent).filter(text => text.includes('text_post_app_info'))"
            )
            for result in responses[:80]:
                try:
                    payloads.append(result.text())
                except BrowserError:
                    continue
            raw = {item["code"]: item for item in posts_from_payloads(payloads)}
            root = raw.get(code)
            if root:
                apply_structured(post, root)
                root_id = as_id(root.get("pk") or root.get("id"))
                for other_code, item in raw.items() if top and root_id else []:
                    if other_code == code or other_code in comments:
                        continue
                    parent_id = as_id(item["text_post_app_info"].get("reply_to_post_id"))
                    username = item["user"].get("username")
                    if parent_id == root_id and username:
                        comments[other_code] = entry_from_dom({
                            "code": other_code, "url": f"https://www.threads.com/@{username}/post/{other_code}",
                            "username": username, "created_at": None, "text": "", "images": [], "metrics": {},
                        })
            for comment_code, entry in comments.items():
                if comment_code in raw:
                    apply_structured(entry, raw[comment_code])

            if not (post["text"] or post["images"]):
                raise RuntimeError("Không trích được chữ hoặc ảnh của bài viết. Giao diện Threads có thể đã thay đổi.")
            available = [entry for entry in comments.values() if entry["text"] or entry["images"]]
            ranked = sorted(available, key=lambda item: (
                item["metrics"]["likes"] is None, -(item["metrics"]["likes"] or 0)
            ))[:top]
            if top and not ranked:
                warn("không lấy được bình luận có nội dung. JSON vẫn chứa bài chính với comments rỗng.")
            save_entry_images(context, [post, *ranked], destination)
            context.close()
            browser.close()
    except BrowserError as exc:
        raise RuntimeError(f"Playwright không đọc được Threads. Kiểm tra Chromium, mạng và storage state. {exc}") from exc

    document = {
        "schema_version": 1, "source_url": post["url"], "post": post, "comments": ranked,
        "scrape": {"top_requested": top, "comments_seen": len(available), "scrolls": attempts,
                   "collected_at": datetime.now(timezone.utc).isoformat()},
    }
    write_atomic(destination, (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def save_session(path: Path) -> None:
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=False)
            context = browser.new_context()
            page = context.new_page()
            page.goto("https://www.threads.com/", wait_until="domcontentloaded")
            input("Đăng nhập Threads trong Chromium, sau đó quay lại terminal và nhấn Enter: ")
            state = context.storage_state()
            write_atomic(path, json.dumps(state, ensure_ascii=False).encode("utf-8"))
            if os.name == "posix":
                path.chmod(0o600)
            browser.close()
        print(f"Đã lưu phiên đăng nhập: {path}")
    except BrowserError as exc:
        raise RuntimeError(f"Không mở được Chromium. Chạy python -m playwright install chromium. {exc}") from exc
    except EOFError as exc:
        raise RuntimeError("Lệnh login cần chạy trong terminal tương tác.") from exc
