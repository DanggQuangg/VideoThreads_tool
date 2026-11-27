from array import array
from pathlib import Path
import re
import subprocess

from .speech import SAMPLE_RATE, SAMPLES_PER_FRAME, ffmpeg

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


def trim_fade_pcm(pcm: bytes, max_frames: int, fade_seconds: float = 0.45) -> bytes:
    """Cap PCM audio to max_frames and apply a smooth fade-out if truncated."""
    total_samples = len(pcm) // 2
    max_samples = min(total_samples, max(0, max_frames * SAMPLES_PER_FRAME))
    if max_samples <= 0:
        return b""
    if total_samples <= max_samples:
        return pcm[:max_samples * 2]
    samples = array("h")
    samples.frombytes(pcm[:max_samples * 2])
    fade_samples = min(max_samples, max(1, round(fade_seconds * SAMPLE_RATE)))
    start = max_samples - fade_samples
    for i in range(start, max_samples):
        samples[i] = round(samples[i] * ((max_samples - i) / fade_samples))
    return samples.tobytes()
