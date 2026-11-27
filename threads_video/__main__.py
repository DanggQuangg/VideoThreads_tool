import argparse
import io
import json
from pathlib import Path
import sys


def nonnegative(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("giá trị phải từ 0 trở lên")
    return number


def scrape_arguments(parser):
    parser.add_argument("url", help="URL bài đăng Threads")
    parser.add_argument("--top", type=nonnegative, default=5, help="số bình luận tối đa (mặc định: 5)")
    parser.add_argument("--scrolls", type=nonnegative, default=10, help="số lần tải thêm bình luận tối đa")
    parser.add_argument("--json", type=Path, default=Path("output/thread.json"), help="tệp JSON trung gian")
    parser.add_argument("--storage-state", type=Path, help="tệp storage state Playwright của phiên đăng nhập")
    parser.add_argument("--headed", action="store_true", help="mở cửa sổ Chromium")


def render_arguments(parser):
    parser.add_argument("--backgrounds", type=Path, default=Path("backgrounds"), help="thư mục video nền")
    parser.add_argument("--photo-sounds", type=Path, help="thư mục hiệu ứng khi ảnh đính kèm xuất hiện")
    parser.add_argument("--output", type=Path, default=Path("output/thread.mp4"), help="tệp MP4 đầu ra")
    parser.add_argument("--voice", default="vi-VN-HoaiMyNeural", help="tên giọng Edge TTS")
    parser.add_argument("--rate", default="+0%", help="tốc độ đọc, ví dụ --rate=-5%%")
    parser.add_argument("--seed", type=int, help="seed để chọn lại cùng video nền")
    parser.add_argument("--font", type=Path, help="đường dẫn font thường hỗ trợ tiếng Việt")
    parser.add_argument("--font-bold", type=Path, help="đường dẫn font đậm hỗ trợ tiếng Việt")
    parser.add_argument("--meme", choices=("hai", "cam-dong", "suy-ngam", "custom"),
                        help="chèn meme theo chủ đề sau bài viết chính")
    parser.add_argument("--meme-images", type=Path, help="thư mục ảnh meme tự chọn")
    parser.add_argument("--meme-sounds", type=Path, help="thư mục âm thanh meme tự chọn")
    parser.add_argument("--bgm", type=Path, help="tệp hoặc thư mục nhạc nền cho video")
    parser.add_argument("--bgm-volume", type=float, default=0.20, help="âm lượng nhạc nền (0.05 - 1.0, mặc định: 0.20)")
    parser.add_argument("--transition-sfx", action="store_true",
                        help="chèn hiệu ứng chuyển cảnh Whoosh + Impact + Reverb giữa các thẻ")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="Tạo video dọc từ bài đăng Threads.")
    commands = parser.add_subparsers(dest="command", required=True)
    scrape = commands.add_parser("scrape", help="Thu thập bài viết và ghi JSON")
    scrape_arguments(scrape)
    render = commands.add_parser("render", help="Dựng MP4 và SRT từ JSON đã lưu")
    render.add_argument("json", type=Path, help="đường dẫn JSON đầu vào")
    render_arguments(render)
    run = commands.add_parser("run", help="Thu thập và dựng video trong một lệnh")
    scrape_arguments(run)
    render_arguments(run)
    login = commands.add_parser("login", help="Lưu phiên Threads sau khi bạn đăng nhập trong Chromium")
    login.add_argument("--storage-state", type=Path, default=Path("threads-state.json"))
    web = commands.add_parser("web", help="Mở ThreadCut Studio trong trình duyệt")
    web.add_argument("--port", type=int, default=8765, help="cổng web trên máy (mặc định: 8765)")
    web.add_argument("--no-open", action="store_true", help="chỉ khởi động máy chủ")
    args = parser.parse_args()

    try:
        if args.command == "web":
            from .web import start_studio

            start_studio(args.port, args.no_open)
        if args.command == "login":
            from .scrape import save_session

            save_session(args.storage_state)
        if args.command in {"scrape", "run"}:
            from .scrape import collect

            collect(args.url, args.json, args.top, args.scrolls, args.storage_state, args.headed)
            print(f"Đã lưu JSON: {args.json}", flush=True)
        if args.command in {"render", "run"}:
            from .render import render_video

            bgm_file = args.bgm if args.bgm and args.bgm.is_file() else None
            bgm_folder = args.bgm if args.bgm and args.bgm.is_dir() else None
            render_video(args.json, args.backgrounds, args.output, args.voice, args.rate,
                         args.seed, args.font, args.font_bold, meme_theme=args.meme or "",
                         photo_sounds=args.photo_sounds, meme_images=args.meme_images, meme_sounds=args.meme_sounds,
                         bgm_file=bgm_file, bgm_folder=bgm_folder, bgm_volume=args.bgm_volume,
                         transition_sfx=args.transition_sfx)
            print(f"Đã xuất: {args.output} và {args.output.with_suffix('.srt')}")
    except KeyboardInterrupt:
        parser.exit(130, "\nĐã dừng.\n")
    except json.JSONDecodeError as exc:
        parser.exit(1, f"Lỗi JSON, dòng {exc.lineno}, cột {exc.colno}: {exc.msg}\n")
    except ModuleNotFoundError as exc:
        parser.exit(1, f"Thiếu thư viện {exc.name}. Chạy python -m pip install -r requirements.txt.\n")
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Lỗi: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
