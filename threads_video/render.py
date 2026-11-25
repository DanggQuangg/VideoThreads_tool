import asyncio
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
import json
from pathlib import Path
import random
import re
import sys
import tempfile
import unicodedata

from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image

from .cards import BODY_HEIGHT, BODY_WIDTH, COUNTERS, HEIGHT, WIDTH, Card, Fonts, contain, layout_text, photo_frame, read_image
from .media import SOUND_EXTENSIONS, VIDEO_EXTENSIONS, media_files, sound_pcm, video_duration
from .memes import ROOT as MEME_ROOT, prepare_meme
from .speech import FPS, SAMPLES_PER_FRAME, VOICE_NAMES, Narration, SpeechError, ffmpeg, reveal_points, synthesize, write_audio_track


@dataclass
class Entry:
    entry: dict
    text: str
    avatar: Image.Image | None
    photos: list[Image.Image]
    label: str
    main: bool


@dataclass
class RenderReport:
    fallback_count: int
    silent_comments: list[str]


class Timeline:
    def __init__(self, work: Path):
        self.work = work
        self.frames = 0
        self.images = []
        self.clips = []
        self.captions = []
        self.photo_events = []

    def add(self, image: Image.Image, frames: int) -> None:
        name = f"frame-{len(self.images):06d}.png"
        image.save(self.work / name, compress_level=1)
        self.images.append((name, frames))
        self.frames += frames

    def write(self) -> None:
        lines = ["ffconcat version 1.0"]
        for name, frames in self.images:
            lines.extend([f"file {name}", f"option framerate {FPS}", f"duration {frames / FPS:.9f}"])
        # Mốc cuối giúp bộ lọc fps giữ đúng thời lượng của ảnh cuối.
        lines.extend([f"file {self.images[-1][0]}", f"option framerate {FPS}"])
        (self.work / "overlay.ffconcat").write_text("\n".join(lines) + "\n", encoding="ascii")
        write_audio_track(self.work / "narration.wav", self.clips, self.frames)

    def write_srt(self) -> None:
        def timestamp(frame: int) -> str:
            seconds, ms = divmod(round(frame * 1000 / FPS), 1000)
            hours, rest = divmod(seconds, 3600)
            minutes, seconds = divmod(rest, 60)
            return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"

        blocks = [f"{i}\n{timestamp(start)} --> {timestamp(end)}\n{text}\n"
                  for i, (start, end, text) in enumerate(self.captions, 1)]
        (self.work / "video.srt").write_text("\n".join(blocks), encoding="utf-8")

    def write_photo_sounds(self, sounds: list[Path], executable: str, rng: random.Random) -> bool:
        if not sounds or not self.photo_events:
            return False
        maximum = max(frames for _, frames in self.photo_events) / FPS
        decoded = {}
        clips = []
        for start, frames in self.photo_events:
            while sounds:
                path = rng.choice(sounds)
                if path not in decoded:
                    try:
                        decoded[path] = sound_pcm(executable, path, maximum)
                    except RuntimeError:
                        decoded[path] = b""
                if pcm := decoded[path]:
                    clips.append((start, Narration(pcm[:frames * SAMPLES_PER_FRAME * 2], frames, [])))
                    break
                sounds.remove(path)
            else:
                raise ValueError("Không đọc được hiệu ứng âm thanh nào trong thư mục đã chọn.")
        write_audio_track(self.work / "photo-sounds.wav", clips, self.frames)
        return True


def load_document(path: Path) -> tuple[dict, list[dict]]:
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(document, dict) or not isinstance(document.get("post"), dict):
        raise ValueError("JSON cần trường post kiểu object.")
    post, comments = document["post"], document.get("comments", [])
    if not isinstance(comments, list):
        raise ValueError("comments phải là một mảng JSON.")
    for label, entry in [("post", post), *((f"comments[{i}]", item) for i, item in enumerate(comments))]:
        if not isinstance(entry, dict) or not isinstance(entry.get("text", ""), str):
            raise ValueError(f"{label} cần là object với trường text kiểu chuỗi.")
        author, metrics = entry.get("author"), entry.get("metrics")
        if author is not None and (not isinstance(author, dict) or any(
            author.get(key) is not None and not isinstance(author[key], str)
            for key in ("name", "username", "avatar_path")
        )):
            raise ValueError(f"{label}.author cần là object, tên và đường dẫn ảnh phải là chuỗi.")
        if metrics is not None and (not isinstance(metrics, dict) or any(
            metrics.get(key) is not None and (type(metrics[key]) is not int or metrics[key] < 0)
            for key in COUNTERS
        )):
            raise ValueError(f"{label}.metrics cần chứa số nguyên không âm hoặc null.")
        if entry.get("created_at") is not None and not isinstance(entry["created_at"], str):
            raise ValueError(f"{label}.created_at cần là chuỗi hoặc null.")
        images = entry.get("images", [])
        if not isinstance(images, list) or any(
            not isinstance(item, dict) or (item.get("path") is not None and not isinstance(item["path"], str))
            for item in images
        ):
            raise ValueError(f"{label}.images cần là mảng object có trường path kiểu chuỗi hoặc null.")
    return post, comments


def build_entries(source: Path, post: dict, comments: list[dict]) -> list[Entry]:
    def load_image(relative: str | None) -> Image.Image | None:
        if not relative:
            return None
        try:
            return read_image(source.parent / relative)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            print(f"Cảnh báo: bỏ qua ảnh {relative}: {exc}", file=sys.stderr)
            return None

    entries = []
    for rank, entry in enumerate([post, *comments]):
        text = unicodedata.normalize("NFC", entry.get("text", "")).replace("\r\n", "\n").replace("\r", "\n").strip()
        photos = [image for item in entry.get("images", []) if (image := load_image(item.get("path")))]
        if not text and not photos:
            if rank == 0:
                raise ValueError("Bài viết cần có chữ hoặc ít nhất một ảnh đọc được.")
            print(f"Cảnh báo: bỏ qua bình luận #{rank} vì thiếu chữ và ảnh.", file=sys.stderr)
            continue
        avatar = load_image((entry.get("author") or {}).get("avatar_path"))
        label = "BÀI VIẾT" if rank == 0 else f"BÌNH LUẬN {rank}"
        entries.append(Entry(entry, text, avatar, photos, label, rank == 0))
    return entries


def display_entry(item: Entry, narration: Narration, fonts: Fonts, timeline: Timeline) -> None:
    text = item.text
    body_font, pages = layout_text(text, fonts, item.main)
    photos = item.photos
    inline = None
    if text and photos and photos[0].width >= photos[0].height:
        room = BODY_HEIGHT - len(pages[-1]) * body_font.line_height - 20
        wanted = min(BODY_WIDTH * photos[0].height // photos[0].width, 640)
        if room >= wanted:
            inline = contain(photos[0], (BODY_WIDTH, room))
            photos = photos[1:]

    if text:
        audio_start = timeline.frames
        timeline.clips.append((audio_start, narration))
        duration = max(len(pages), narration.frames)
        reveal_frames = [frame for frame, _ in narration.reveals]
        revealed_chars = [position for _, position in narration.reveals]

        def at(position: int) -> int:
            index = bisect_right(revealed_chars, position)
            return min(duration - 1, reveal_frames[index] if index < len(reveal_frames) else duration - 1)

        lines = [(start, end) for page in pages for start, end in page if start < end]
        captions: dict[int, str] = {}
        for i in range(0, len(lines), 2):
            start = 0 if i == 0 else at(lines[i][0])
            caption = "\n".join(text[left:right] for left, right in lines[i:i + 2])
            captions[start] = (captions[start] + "\n" if start in captions else "") + caption
        times = list(captions) + [duration]
        timeline.captions.extend((audio_start + start, audio_start + end, captions[start])
                                 for start, end in zip(times, times[1:]))

        starts = [0]
        for index, page in enumerate(pages[1:], 1):
            start = min(at(page[0][0]), duration - len(pages) + index)
            starts.append(max(starts[-1] + 1, start))
        for index, (start, end) in enumerate(zip(starts, starts[1:] + [duration])):
            photo = inline if index == len(pages) - 1 else None
            card = Card(item.entry, text, pages[index], body_font,
                        photo, item.avatar, item.label, fonts)
            if photo is not None:
                timeline.photo_events.append((timeline.frames, end - start + 9))
            if item.main or not narration.pcm:
                timeline.add(card.frame(len(text)), end - start)
            else:
                steps = sorted({start, end, *(frame for frame in reveal_frames if start < frame < end),
                                *(frame for frame in captions if start < frame < end)})
                for frame, next_frame in zip(steps, steps[1:]):
                    previous = bisect_right(reveal_frames, frame) - 1
                    visible = revealed_chars[previous] if previous >= 0 else 0
                    caption_time = times[bisect_right(times, frame) - 1]
                    timeline.add(card.frame(visible, captions[caption_time]), next_frame - frame)
        timeline.add(card.frame(len(text)), 9)
    for photo in photos:
        frames = round(2.6 * FPS)
        timeline.photo_events.append((timeline.frames, frames))
        timeline.add(photo_frame(photo), frames)


async def compose(entries: list[Entry], fonts: Fonts, timeline: Timeline,
                  voice: str, rate: str, executable: str,
                  progress: Callable[[str, int], None] | None = None,
                  speech_cache: Path | None = None,
                  meme: tuple[Image.Image, bytes, int] | None = None, *,
                  fallback_voice: str | None = None, silent_on_error: bool = False) -> RenderReport:
    report = RenderReport(0, [])
    for number, item in enumerate(entries, 1):
        message = f"Đang dựng thẻ {number}/{len(entries)}…"
        percent = 8 + 78 * (number - 1) // len(entries)
        print(message, flush=True)
        if progress:
            progress(message, percent)
        try:
            narration = await synthesize(item.text, voice, rate, executable, speech_cache)
        except SpeechError as primary:
            error = str(primary)
            if fallback_voice and fallback_voice != voice:
                message = f"Đang thử giọng {VOICE_NAMES.get(fallback_voice, fallback_voice)} cho {item.label.lower()}…"
                print(message, flush=True)
                if progress:
                    progress(message, percent)
                try:
                    narration = await synthesize(item.text, fallback_voice, rate, executable, speech_cache)
                except SpeechError as fallback:
                    error += f" {fallback}"
                else:
                    report.fallback_count += 1
                    error = None
            if error is not None:
                if item.main or not silent_on_error:
                    error_type = SpeechError if fallback_voice and fallback_voice != voice else type(primary)
                    raise error_type(f"{item.label.capitalize()}. {error}") from primary
                report.silent_comments.append(item.label.lower())
                frames = max(3 * FPS, round(len(item.text.split()) / 3 * FPS))
                narration = Narration(b"", frames, reveal_points(item.text, [], frames))
                print(f"Giữ chữ cho {item.label.lower()}; Edge TTS chưa tạo được âm thanh.", file=sys.stderr)
        display_entry(item, narration, fonts, timeline)
        if item.main and meme:
            frame, pcm, frames = meme
            timeline.clips.append((timeline.frames, Narration(pcm, frames, [])))
            timeline.add(frame, frames)
    return report


def render_video(source: Path, backgrounds: Path, output: Path, voice: str, rate: str,
                 seed: int | None, font: Path | None, font_bold: Path | None,
                 progress: Callable[[str, int], None] | None = None, *,
                 fallback_voice: str | None = None, speech_cache: Path | None = None,
                 meme_theme: str = "", meme_root: Path = MEME_ROOT,
                 photo_sounds: Path | None = None, meme_images: Path | None = None,
                 meme_sounds: Path | None = None, silent_on_error: bool = False) -> RenderReport:
    if source.suffix.lower() != ".json":
        raise ValueError("Đầu vào render cần là tệp .json.")
    if output.suffix.lower() != ".mp4":
        raise ValueError("--output cần có đuôi .mp4.")
    if not backgrounds.is_dir():
        raise ValueError(f"Không tìm thấy thư mục video nền: {backgrounds}")
    candidates = [path for path in media_files(backgrounds, VIDEO_EXTENSIONS) if path != output.resolve()]
    if not candidates:
        raise ValueError(f"Không có MP4/MOV/MKV/WebM phù hợp trong {backgrounds}.")
    sounds = media_files(photo_sounds, SOUND_EXTENSIONS) if photo_sounds is not None else []
    if photo_sounds is not None and not sounds:
        raise ValueError(f"Không có tệp hiệu ứng âm thanh phù hợp trong {photo_sounds}.")
    rng = random.Random(seed)
    rng.shuffle(candidates)
    post, comments = load_document(source)
    fonts = Fonts(font, font_bold)
    entries = build_entries(source, post, comments)
    executable = get_ffmpeg_exe()
    meme = (prepare_meme(meme_theme, meme_root, executable, rng, image_folder=meme_images, sound_folder=meme_sounds)
            if meme_theme else None)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="threads-video-", dir=output.parent.resolve()) as temp:
        work = Path(temp)
        timeline = Timeline(work)
        report = asyncio.run(compose(entries, fonts, timeline, voice, rate, executable, progress, speech_cache,
                                     meme, fallback_voice=fallback_voice, silent_on_error=silent_on_error))
        timeline.write()
        timeline.write_srt()
        has_effects = timeline.write_photo_sounds(sounds, executable, rng)
        crop = (
            f"scale=w='if(gte(dar,{WIDTH}/{HEIGHT}),ceil({HEIGHT}*dar/2)*2,{WIDTH})'"
            f":h='if(gte(dar,{WIDTH}/{HEIGHT}),{HEIGHT},ceil({WIDTH}/dar/2)*2)',"
            f"setsar=1,crop=w={WIDTH}:h={HEIGHT}:x=(iw-ow)/2:y=(ih-oh)/2:exact=1,"
            f"fps={FPS}:start_time=0,eq=brightness=-0.045:saturation=0.85"
        )
        filters = f"[0:V:0]{crop}[bg];[1:v]fps={FPS},format=rgba[cards];[bg][cards]overlay=0:0[out]"
        effect_input = []
        audio_map = "2:a:0"
        if has_effects:
            effect_input = ["-i", "photo-sounds.wav"]
            filters += (";[2:a:0][3:a:0]amix=inputs=2:weights='1 0.35':normalize=0,"
                        "alimiter=limit=0.95:level=0:latency=1[audio]")
            audio_map = "[audio]"
        last_error = None
        duration = timeline.frames / FPS
        if progress:
            progress("Đang ghép nền, giọng đọc và phụ đề…", 90)
        for background in candidates:
            try:
                length = video_duration(executable, background)
            except RuntimeError as exc:
                last_error = exc
                print(f"Cảnh báo: không dùng được nền {background.name}.", file=sys.stderr)
                continue
            attempts = [["-stream_loop", "-1"]]
            if length is not None and length >= duration:
                start = rng.uniform(0, max(0, length - duration - 1 / FPS))
                print(f"Cắt {duration:.2f}s từ giây {start:.2f} của {background.name}.", flush=True)
                attempts.insert(0, ["-ss", f"{start:.6f}"])
            for input_flags in attempts:
                try:
                    result = ffmpeg(executable, "-y", "-xerror", *input_flags, "-i", str(background),
                                    "-f", "concat", "-safe", "0", "-i", "overlay.ffconcat", "-i", "narration.wav",
                                    *effect_input, "-filter_complex_threads", "2", "-filter_complex", filters,
                                    "-map", "[out]", "-map", audio_map, "-t", f"{duration:.9f}",
                                    "-c:v", "libx264", "-threads", "4", "-preset", "fast", "-crf", "20",
                                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                                    "-nostats", "-progress", "pipe:1", "video.mp4", cwd=work)
                    frames = re.findall(rb"^frame=\s*(\d+)", result, flags=re.MULTILINE)
                    if not frames or int(frames[-1]) != timeline.frames:
                        raise RuntimeError(f"Nền {background.name} không tạo đủ số khung hình.")
                    break
                except RuntimeError as exc:
                    last_error = exc
                    if input_flags[0] == "-ss":
                        print(f"Cảnh báo: thử lại nền {background.name} từ đầu: {exc}", file=sys.stderr)
            else:
                print(f"Cảnh báo: không dùng được nền {background.name}.", file=sys.stderr)
                continue
            break
        else:
            raise RuntimeError(f"Không mã hóa được video với các tệp nền. {last_error}")
        (work / "video.mp4").replace(output)
        (work / "video.srt").replace(output.with_suffix(".srt"))
    return report
