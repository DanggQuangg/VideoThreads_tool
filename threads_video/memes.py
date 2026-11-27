from pathlib import Path
import random
import re
import unicodedata

from PIL import Image

from .cards import photo_frame, read_image
from .media import SOUND_EXTENSIONS, media_files, sound_pcm, trim_fade_pcm
from .speech import FPS, SAMPLES_PER_FRAME

ROOT = Path(__file__).resolve().parents[1]
THEMES = {"hai": "Hài", "cam-dong": "Cảm động", "suy-ngam": "Suy ngẫm"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp"}


def theme_key(name: str) -> str:
    normalized = unicodedata.normalize("NFD", name.casefold().replace("đ", "d"))
    return re.sub(r"[^a-z]", "", normalized)


def load_files(root: Path, folder_name: str, theme: str, extensions: set[str]) -> list[Path]:
    def is_match(path: Path) -> bool:
        return path.is_dir() and theme_key(path.name) == theme_key(theme)

    folders = []
    parent = root / folder_name
    if parent.is_dir():
        folders.extend(path for path in parent.iterdir() if is_match(path))
    if root.is_dir():
        folders.extend(path / folder_name for path in root.iterdir() if is_match(path))
    matched = sorted({file for folder in folders if folder.is_dir() for file in folder.rglob("*")
                      if file.is_file() and file.suffix.lower() in extensions})
    if matched or not parent.is_dir():
        return matched
    return sorted({file.resolve() for file in parent.rglob("*")
                   if file.is_file() and file.suffix.lower() in extensions})


def meme_files(theme: str, root: Path = ROOT, *, image_folder: Path | None = None,
               sound_folder: Path | None = None) -> tuple[list[Path], list[Path]]:
    if theme not in THEMES and theme != "custom":
        raise ValueError("Hãy chọn chủ đề meme hoặc thư mục tự chọn.")
    images = (media_files(image_folder, IMAGE_EXTENSIONS) if image_folder is not None
              else load_files(root, "images", theme, IMAGE_EXTENSIONS) if theme in THEMES else [])
    sounds = (media_files(sound_folder, SOUND_EXTENSIONS) if sound_folder is not None
              else load_files(root, "musics", theme, SOUND_EXTENSIONS) if theme in THEMES else [])
    return images, sounds


def missing_meme(theme: str, *, custom_folders: bool = False) -> str:
    if theme == "custom" or custom_folders:
        return "Hãy chọn thư mục có ảnh meme và thư mục có âm thanh phù hợp."
    return f"Chọn thư mục riêng hoặc thêm ảnh vào images/{theme}/ và âm thanh vào musics/{theme}/."


def prepare_meme(theme: str, root: Path, executable: str,
                 rng: random.Random, *, image_folder: Path | None = None,
                 sound_folder: Path | None = None,
                 image_file: Path | None = None,
                 sound_file: Path | None = None) -> tuple[Image.Image, bytes, int]:
    images, sounds = meme_files(theme, root, image_folder=image_folder, sound_folder=sound_folder)
    if (not image_file and not images) or (not sound_file and not sounds):
        raise ValueError(missing_meme(theme, custom_folders=bool(image_folder or sound_folder)))
    label = THEMES.get(theme, "tự chọn")

    if image_file is not None:
        try:
            frame = photo_frame(read_image(image_file))
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Không đọc được ảnh meme '{image_file.name}'.") from exc
    else:
        rng.shuffle(images)
        for picture in images:
            try:
                frame = photo_frame(read_image(picture))
                break
            except (OSError, ValueError, Image.DecompressionBombError):
                continue
        else:
            raise ValueError(f"Không đọc được ảnh nào trong bộ meme {label}.")

    if sound_file is not None:
        try:
            pcm = sound_pcm(executable, sound_file)
        except RuntimeError as exc:
            raise ValueError(f"Không đọc được tệp âm thanh meme '{sound_file.name}'.") from exc
        if not pcm:
            raise ValueError(f"Tệp âm thanh meme '{sound_file.name}' không có dữ liệu.")
    else:
        rng.shuffle(sounds)
        for sound in sounds:
            try:
                pcm = sound_pcm(executable, sound)
            except RuntimeError:
                continue
            if pcm:
                break
        else:
            raise ValueError(f"Không đọc được tệp âm thanh nào trong bộ meme {label}.")

    max_frames = round(2.5 * FPS)
    pcm = trim_fade_pcm(pcm, max_frames)
    frames = max(round(1.5 * FPS), min(max_frames, (len(pcm) + 2 * SAMPLES_PER_FRAME - 1) // (2 * SAMPLES_PER_FRAME)))
    return frame, pcm, frames
