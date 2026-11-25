from pathlib import Path
import re
import subprocess

from .speech import SAMPLE_RATE, ffmpeg

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}
SOUND_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma"}


def media_files(directory: Path, extensions: set[str]) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(path.resolve() for path in directory.iterdir()
                  if path.is_file() and path.suffix.lower() in extensions)


def video_duration(executable: str, path: Path) -> float | None:
    # imageio-ffmpeg ships FFmpeg without a separate FFprobe executable.
    result = subprocess.run(
        [executable, "-hide_banner", "-nostdin", "-i", str(path), "-map", "0:V:0",
         "-c:v", "copy", "-frames:v", "1", "-f", "null", "-"],
        capture_output=True, check=False, encoding="utf-8", errors="replace",
    )
    if result.returncode:
        raise RuntimeError(f"Không đọc được luồng hình của {path.name}.")
    duration = re.search(r"Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)", result.stderr)
    if duration is None:
        return None
    return int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3])


def sound_pcm(executable: str, path: Path, seconds: float | None = None) -> bytes:
    limit = ["-t", f"{seconds:.9f}"] if seconds is not None else []
    return ffmpeg(executable, "-i", str(path), "-map", "0:a:0", "-vn", *limit, "-ac", "1",
                  "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1")
