from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Lock, RLock, Timer
from uuid import uuid4
import webbrowser

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException

from .files import write_atomic
from .media import SOUND_EXTENSIONS, VIDEO_EXTENSIONS, media_files
from .memes import IMAGE_EXTENSIONS, THEMES, meme_files, missing_meme
from .render import render_video
from .scrape import collect, post_code
from .speech import VOICE_FALLBACKS, VOICE_NAMES, EmptySpeechError

ROOT = Path(__file__).resolve().parents[1]
STUDIO = Path(__file__).with_name("studio")
LIBRARY = ROOT / "backgrounds"
SESSION = ROOT / "threads-state.json"
PROJECTS = ROOT / "output" / "studio"
UPLOAD_MB = 512
ACTIVE = {"collecting", "rendering"}

app = Flask(__name__, static_folder=STUDIO / "static", static_url_path="/static")
app.config.update(MAX_CONTENT_LENGTH=UPLOAD_MB * 1024 * 1024, TRUSTED_HOSTS=["127.0.0.1", "localhost"])
app.json.ensure_ascii = False
executor = ThreadPoolExecutor(max_workers=2)
lock = RLock()
folder_dialog_lock = Lock()
MEDIA_FOLDERS = {
    "background": ("Chọn thư mục video nền", VIDEO_EXTENSIONS, "video nền"),
    "photo_sounds": ("Chọn thư mục hiệu ứng ảnh", SOUND_EXTENSIONS, "hiệu ứng âm thanh"),
    "meme_images": ("Chọn thư mục ảnh meme", IMAGE_EXTENSIONS, "ảnh meme"),
    "meme_sounds": ("Chọn thư mục âm thanh meme", SOUND_EXTENSIONS, "âm thanh meme"),
}


@dataclass
class Project:
    id: str
    status: str = "collecting"
    phase: str = "Đang mở bài Threads…"
    progress: int | None = None
    error: str = ""
    fallback_used: str | None = None
    fallback_count: int = 0
    silent_comments: list[str] = field(default_factory=list)

    @property
    def directory(self) -> Path:
        return PROJECTS / self.id


projects: dict[str, Project] = {}


def state(project: Project, status: str, phase: str, progress: int | None = None, error: str = "") -> None:
    with lock:
        project.status, project.phase, project.progress, project.error = status, phase, progress, error


def get_project(project_id: str) -> Project:
    if not re.fullmatch(r"[a-f0-9]{32}", project_id):
        abort(404, "Dự án này không tồn tại.")
    with lock:
        if project_id not in projects:
            folder = PROJECTS / project_id
            if not folder.is_dir():
                abort(404, "Dự án này không tồn tại.")
            if (folder / "video.mp4").is_file() and (folder / "video.srt").is_file():
                try:
                    render_info = read_json(folder / "render-info.json")
                except (OSError, ValueError):
                    render_info = {}
                if not isinstance(render_info, dict):
                    render_info = {}
                projects[project_id] = Project(
                    project_id, "complete", "Video đã sẵn sàng", 100,
                    fallback_used=render_info.get("fallback_used"),
                    fallback_count=render_info.get("fallback_count", 0),
                    silent_comments=render_info.get("silent_comments", []),
                )
            elif (folder / "source.json").is_file():
                projects[project_id] = Project(project_id, "ready", "Đã lấy nội dung")
            else:
                projects[project_id] = Project(
                    project_id, "collection_failed", "Chưa lấy được bài", error="Lần lấy bài trước đã bị gián đoạn."
                )
        return projects[project_id]


def summary(project: Project) -> dict:
    with lock:
        content = project.directory / "source.json"
        return {"id": project.id, "status": project.status, "phase": project.phase,
                "progress": project.progress, "error": project.error, "has_content": content.is_file(),
                "fallback_used": project.fallback_used,
                "fallback_count": project.fallback_count, "silent_comments": project.silent_comments,
                "has_video": (project.directory / "video.mp4").is_file()
                and (project.directory / "video.srt").is_file()}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def bounded_int(value, low: int, high: int, label: str) -> int:
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value):
        value = int(value)
    if type(value) is not int or not low <= value <= high:
        abort(400, f"{label} cần nằm trong khoảng {low} đến {high}.")
    return value


def library_count() -> int:
    return len(media_files(LIBRARY, VIDEO_EXTENSIONS))


def media_directory(value: object, kind: str, *, require_files: bool) -> tuple[Path, int]:
    if not isinstance(value, str) or not value.strip():
        abort(400, "Hãy chọn thư mục hoặc nhập đường dẫn đầy đủ.")
    _, extensions, label = MEDIA_FOLDERS[kind]
    try:
        directory = Path(value.strip().strip('"')).expanduser()
        if not directory.is_absolute() or not directory.is_dir():
            abort(400, "Không tìm thấy thư mục. Hãy chọn lại hoặc kiểm tra đường dẫn.")
        directory = directory.resolve()
        count = len(media_files(directory, extensions))
    except (OSError, RuntimeError, ValueError):
        abort(400, "Không thể đọc thư mục đã chọn.")
    if require_files and not count:
        abort(400, f"Thư mục đã chọn chưa có tệp {label} phù hợp.")
    return directory, count


def choose_media_folder(title: str, directory: Path) -> str:
    if not folder_dialog_lock.acquire(blocking=False):
        abort(409, "Hãy đóng hộp thoại chọn thư mục đang mở.")
    try:
        command = [sys.executable, "-m", "threads_video.folder_dialog", title, str(directory)]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, check=True, timeout=180,
                                encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return result.stdout
    except (OSError, subprocess.SubprocessError):
        abort(400, "Không mở được hộp thoại. Bạn có thể dán đường dẫn thư mục vào ô bên cạnh.")
    finally:
        folder_dialog_lock.release()


@app.before_request
def require_same_origin():
    if request.method == "POST" and request.headers.get("Origin") not in (None, request.host_url.rstrip("/")):
        abort(403, "Hãy mở Studio từ địa chỉ máy chủ trên máy của bạn.")


@app.after_request
def response_headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.errorhandler(HTTPException)
def http_error(error):
    message = (f"Video nền vượt quá giới hạn {UPLOAD_MB} MB."
               if error.code == 413 else error.description)
    return jsonify(error=message), error.code


@app.errorhandler(OSError)
def disk_error(error):
    app.logger.error("Không thể đọc hoặc ghi tệp Studio", exc_info=error)
    return jsonify(error="Studio không thể đọc hoặc ghi tệp. Kiểm tra dung lượng và quyền thư mục."), 500


@app.get("/")
def index():
    return send_from_directory(STUDIO / "static", "index.html")


@app.get("/api/options")
def options():
    memes = {}
    for theme in THEMES:
        images, sounds = meme_files(theme, ROOT)
        memes[theme] = {"images": len(images), "sounds": len(sounds)}
    return jsonify(library_count=library_count(), has_session=SESSION.is_file(), max_upload_mb=UPLOAD_MB,
                   memes=memes)


@app.post("/api/media-folder")
def media_folder():
    data = request.get_json(silent=True)
    kind = data.get("kind") if isinstance(data, dict) else None
    if not isinstance(kind, str) or kind not in MEDIA_FOLDERS:
        abort(400, "Loại thư mục không hợp lệ.")
    value = data.get("path")
    if data.get("choose") is True:
        previous = Path(value.strip().strip('"')) if isinstance(value, str) and value.strip() else ROOT
        if not previous.is_absolute() or not previous.is_dir():
            previous = ROOT
        value = choose_media_folder(MEDIA_FOLDERS[kind][0], previous)
        if not value:
            return jsonify(cancelled=True)
    directory, count = media_directory(value, kind, require_files=False)
    return jsonify(path=str(directory), count=count)


def collect_project(project: Project, url: str, top: int, scrolls: int, demo: bool, use_session: bool) -> None:
    try:
        path = project.directory / "source.json"
        if demo:
            source = read_json(ROOT / "examples" / "thread.json")
            source["comments"] = source["comments"][:top]
            write_atomic(path, json.dumps(source, ensure_ascii=False, indent=2).encode("utf-8"))
        else:
            collect(url, path, top, scrolls, SESSION if use_session else None, False)
        state(project, "ready", "Đã lấy nội dung")
    except (OSError, ValueError, RuntimeError) as exc:
        state(project, "collection_failed", "Chưa lấy được bài", error=str(exc).split("\n")[0])
    except Exception:
        app.logger.exception("Lỗi khi thu thập Threads")
        state(project, "collection_failed", "Chưa lấy được bài", error="Đã xảy ra lỗi khi mở bài Threads.")


@app.post("/api/projects")
def new_project():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "Yêu cầu lấy bài không hợp lệ.")
    demo, use_session = data.get("demo") is True, data.get("use_session") is True
    url = data.get("url", "")
    if not demo:
        try:
            valid = isinstance(url, str) and len(url) <= 2048 and post_code(url.strip())
        except ValueError:
            valid = False
        if not valid:
            abort(400, "Hãy nhập URL của một bài đăng Threads.")
        url = url.strip()
    top = bounded_int(data.get("top", 5), 0, 50, "Số bình luận")
    scrolls = bounded_int(data.get("scrolls", 10), 0, 30, "Số lần cuộn")
    if use_session and not demo and not SESSION.is_file():
        abort(400, "Chưa có phiên Threads đã lưu trên máy.")
    project = Project(uuid4().hex)
    project.directory.mkdir(parents=True)
    with lock:
        projects[project.id] = project
    executor.submit(collect_project, project, url, top, scrolls, demo, use_session)
    return jsonify(summary(project)), 202


@app.get("/api/projects/<project_id>")
def project_status(project_id: str):
    project = get_project(project_id)
    payload = summary(project)
    if payload["has_content"] and request.args.get("content") == "1":
        payload["document"] = read_json(project.directory / "source.json")
    return jsonify(payload)


def edited_source(project: Project) -> dict:
    original = read_json(project.directory / "source.json")
    try:
        edit = json.loads(request.form.get("edit", ""))
    except ValueError:
        abort(400, "Nội dung chỉnh sửa không hợp lệ.")
    if not isinstance(edit, dict) or not isinstance(edit.get("text"), str) or not isinstance(edit.get("comments"), list):
        abort(400, "Cần nhập nội dung bài viết và danh sách bình luận.")
    text = edit["text"].strip()
    if len(text) > 16000:
        abort(400, "Nội dung bài viết tối đa 16.000 ký tự.")
    if not text and not any(photo.get("path") for photo in original["post"].get("images", [])):
        abort(400, "Bài viết cần có nội dung để đọc hoặc ảnh đã tải được.")
    original["post"]["text"] = text
    selected, seen = [], set()
    for comment in edit["comments"]:
        if not isinstance(comment, dict) or not isinstance(comment.get("text"), str):
            abort(400, "Nội dung bình luận không hợp lệ.")
        index = bounded_int(comment.get("index"), 0, len(original["comments"]) - 1, "Vị trí bình luận")
        if index in seen or len(comment["text"]) > 16000:
            abort(400, "Bình luận bị trùng hoặc vượt quá 16.000 ký tự.")
        seen.add(index)
        selected.append({**original["comments"][index], "text": comment["text"].strip()})
    original["comments"] = selected
    return original


def render_project(project: Project, background: Path, voice: str, rate: str,
                   upload: tempfile.TemporaryDirectory | None, fallback_voice: str | None,
                   meme_theme: str, photo_sounds: Path | None, meme_images: Path | None,
                   meme_sounds: Path | None, silent_on_error: bool) -> None:
    def progress(message: str, percent: int):
        state(project, "rendering", message, percent)

    try:
        folder = project.directory
        report = render_video(folder / "edition.json", background, folder / "video.mp4", voice, rate,
                              None, None, None, progress=progress, fallback_voice=fallback_voice,
                              speech_cache=folder / "speech-cache", meme_theme=meme_theme, meme_root=ROOT,
                              photo_sounds=photo_sounds, meme_images=meme_images, meme_sounds=meme_sounds,
                              silent_on_error=silent_on_error)
        fallback_used = VOICE_NAMES.get(fallback_voice) if report.fallback_count else None
        try:
            info = json.dumps({"fallback_used": fallback_used, "fallback_count": report.fallback_count,
                               "silent_comments": report.silent_comments}, ensure_ascii=False)
            write_atomic(folder / "render-info.json", info.encode("utf-8"))
        except OSError:
            app.logger.warning("Không lưu được thông tin giọng của video", exc_info=True)
        with lock:
            project.fallback_used = fallback_used
            project.fallback_count = report.fallback_count
            project.silent_comments = report.silent_comments
            state(project, "complete", "Video đã sẵn sàng", 100)
    except EmptySpeechError as exc:
        state(project, "render_failed", "Chưa xuất được video",
              error=f"{exc} Chọn giọng khác hoặc bật giọng dự phòng trong mục Giọng đọc.")
    except (OSError, ValueError, RuntimeError) as exc:
        state(project, "render_failed", "Chưa xuất được video", error=str(exc).split("\n")[0])
    except Exception:
        app.logger.exception("Lỗi khi xuất video")
        state(project, "render_failed", "Chưa xuất được video", error="Đã xảy ra lỗi khi dựng video.")
    finally:
        if upload:
            upload.cleanup()


@app.post("/api/projects/<project_id>/render")
def start_render(project_id: str):
    project = get_project(project_id)
    if not (project.directory / "source.json").is_file():
        abort(409, "Hãy lấy bài Threads hoặc dùng bài mẫu trước.")
    source = request.form.get("background")
    voice = request.form.get("voice")
    if voice not in VOICE_NAMES:
        abort(400, "Hãy chọn một giọng đọc tiếng Việt.")
    fallback_voice = None
    if request.form.get("voice_fallback") == "1":
        fallback_voice = VOICE_FALLBACKS[voice]
    meme_theme = request.form.get("meme_theme", "")
    meme_images = meme_sounds = None
    if meme_theme:
        if meme_theme not in THEMES and meme_theme != "custom":
            abort(400, "Hãy chọn chủ đề meme hoặc thư mục tự chọn.")
        image_value = request.form.get("meme_images_folder", "").strip()
        sound_value = request.form.get("meme_sounds_folder", "").strip()
        if image_value:
            meme_images, _ = media_directory(image_value, "meme_images", require_files=True)
        if sound_value:
            meme_sounds, _ = media_directory(sound_value, "meme_sounds", require_files=True)
        images, sounds = meme_files(meme_theme, ROOT, image_folder=meme_images, sound_folder=meme_sounds)
        if not images or not sounds:
            abort(400, missing_meme(meme_theme, custom_folders=bool(meme_images or meme_sounds)))
    silent_on_error = request.form.get("silent_on_error") == "1"
    rate = bounded_int(request.form.get("rate"), -25, 25, "Tốc độ đọc")
    edits = edited_source(project)
    sound_path = request.form.get("photo_sounds_folder", "").strip()
    photo_sounds = media_directory(sound_path, "photo_sounds", require_files=True)[0] if sound_path else None
    upload = None
    if source == "sample":
        background = STUDIO / "backgrounds"
    elif source == "library":
        if not library_count():
            abort(400, "Thư mục backgrounds/ chưa có video. Hãy chọn một tệp hoặc dùng nền mẫu.")
        background = LIBRARY
    elif source == "folder":
        background, _ = media_directory(request.form.get("background_folder"), "background", require_files=True)
    elif source == "upload":
        file = request.files.get("file")
        suffix = Path(file.filename).suffix.lower() if file and file.filename else ""
        if suffix not in VIDEO_EXTENSIONS:
            abort(400, "Hãy chọn tệp MP4, MOV, MKV hoặc WebM.")
        upload = tempfile.TemporaryDirectory(prefix="background-", dir=project.directory)
        background = Path(upload.name)
        try:
            file.save(background / ("clip" + suffix))
        except OSError:
            upload.cleanup()
            raise
    else:
        abort(400, "Hãy chọn video nền.")

    try:
        with lock:
            if project.status in ACTIVE:
                abort(409, "Dự án đang xử lý. Hãy chờ công việc hiện tại hoàn tất.")
            write_atomic(project.directory / "edition.json", json.dumps(edits, ensure_ascii=False, indent=2).encode("utf-8"))
            state(project, "rendering", "Đang chuẩn bị dựng video…", 3)
            executor.submit(render_project, project, background, voice, f"{rate:+d}%", upload,
                            fallback_voice, meme_theme, photo_sounds, meme_images, meme_sounds, silent_on_error)
    except Exception:
        if upload:
            upload.cleanup()
        raise
    return jsonify(summary(project)), 202


@app.get("/api/projects/<project_id>/assets/<name>")
def asset(project_id: str, name: str):
    folder = get_project(project_id).directory / "source-assets"
    return send_from_directory(folder, name)


@app.get("/api/projects/<project_id>/files/<kind>")
def project_file(project_id: str, kind: str):
    filename = {"video": "video.mp4", "srt": "video.srt", "json": "edition.json"}.get(kind)
    if filename is None:
        abort(404, "Tệp không tồn tại.")
    path = get_project(project_id).directory / filename
    if not path.is_file():
        abort(404, "Tệp chưa sẵn sàng.")
    return send_file(path, as_attachment=kind != "video" or request.args.get("download") == "1",
                     download_name={"video": "threadcut.mp4", "srt": "threadcut.srt", "json": "threadcut.json"}[kind])


def start_studio(port: int, no_open: bool) -> None:
    if not 1 <= port <= 65535:
        raise ValueError("Cổng web cần nằm trong khoảng 1 đến 65535.")
    url = f"http://127.0.0.1:{port}"
    print(f"ThreadCut Studio: {url}", flush=True)
    if not no_open:
        timer = Timer(0.8, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
