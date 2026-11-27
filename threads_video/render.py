import asyncio
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
import json
from math import ceil
from pathlib import Path
import random
import re
import sys
import tempfile
import unicodedata

from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image

from .cards import BODY_HEIGHT, BODY_WIDTH, COUNTERS, HEIGHT, WIDTH, Card, Fonts, contain, layout_text, photo_frame, read_image
from .media import SOUND_EXTENSIONS, VIDEO_EXTENSIONS, media_files, sound_pcm, trim_fade_pcm, video_duration
from .memes import ROOT as MEME_ROOT, prepare_meme
from .speech import FPS, SAMPLES_PER_FRAME, VOICE_NAMES, Narration, SpeechError, ffmpeg, reveal_points, synthesize, write_audio_track, write_layered_audio_track

TRANSITIONS_DIR = Path(__file__).resolve().with_name("studio") / "transitions"


@dataclass
class Entry:
    entry: dict
    text: str
    avatar: Image.Image | None
    photos: list[Image.Image]
    label: str
    main: bool
    sound_pcm: bytes | None = None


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
        self.sound_events = []
        self.cut_frames = []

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
        pool: list[Path] = []
        last_path: Path | None = None
        for start, frames in self.photo_events:
            while sounds:
                if not pool:
                    pool = list(sounds)
                    rng.shuffle(pool)
                    if len(pool) > 1 and pool[-1] == last_path:
                        pool[0], pool[-1] = pool[-1], pool[0]
                path = pool.pop()
                if path not in decoded:
                    try:
                        decoded[path] = sound_pcm(executable, path, maximum)
                    except RuntimeError:
                        decoded[path] = b""
                if pcm := decoded[path]:
                    last_path = path
                    clips.append((start, Narration(pcm[:frames * SAMPLES_PER_FRAME * 2], frames, [])))
                    break
                sounds.remove(path)
                pool = [item for item in pool if item != path]
            else:
                raise ValueError("Không đọc được hiệu ứng âm thanh nào trong thư mục đã chọn.")
        write_audio_track(self.work / "photo-sounds.wav", clips, self.frames)
        return True

    def write_comment_sounds(self) -> bool:
        if not self.sound_events:
            return False
        clips = [(start, Narration(pcm, ceil(len(pcm) / (2 * SAMPLES_PER_FRAME)), []))
                 for start, pcm in self.sound_events]
        write_audio_track(self.work / "comment-sounds.wav", clips, self.frames)
        return True

    def write_transition_sounds(self, executable: str, transitions_dir: Path = TRANSITIONS_DIR) -> bool:
        if not self.cut_frames or not transitions_dir.is_dir():
            return False
        layers = load_transition_layers(executable, transitions_dir)
        events = build_transition_events(self.cut_frames, layers)
        if not events:
            return False
        write_layered_audio_track(self.work / "transition-sounds.wav", events, self.frames)
        return True


def load_transition_layers(executable: str, transitions_dir: Path = TRANSITIONS_DIR) -> dict[str, bytes]:
    if not transitions_dir.is_dir():
        return {}
    layers: dict[str, bytes] = {}
    for name in ("whoosh", "impact", "reverb"):
        matches = [p for p in sorted(transitions_dir.iterdir())
                   if p.is_file() and p.stem.lower() == name and p.suffix.lower() in SOUND_EXTENSIONS]
        if matches:
            try:
                layers[name] = sound_pcm(executable, matches[0])
            except RuntimeError:
                pass
    return layers


def build_transition_events(cut_frames: list[int], layers: dict[str, bytes]) -> list[tuple[int, bytes, float]]:
    if not layers or not cut_frames:
        return []
    pre_frames = round(0.33 * FPS)
    events: list[tuple[int, bytes, float]] = []
    for cut in cut_frames:
        if whoosh := layers.get("whoosh"):
            events.append((max(0, cut - pre_frames), whoosh, 0.70))
        if impact := layers.get("impact"):
            events.append((cut, impact, 0.65))
        if reverb := layers.get("reverb"):
            events.append((cut, reverb, 0.50))
    return events


def scan_music_library(root: Path) -> tuple[dict[str, list[Path]], list[Path]]:
    musics_dir = root / "musics"
    if not musics_dir.is_dir():
        return {}, []
    by_theme: dict[str, list[Path]] = {}
    all_files: list[Path] = []
    for child in sorted(musics_dir.iterdir()):
        if child.is_dir():
            files = sorted(p.resolve() for p in child.rglob("*")
                           if p.is_file() and p.suffix.lower() in SOUND_EXTENSIONS)
            if files:
                by_theme[child.name] = files
                all_files.extend(files)
        elif child.is_file() and child.suffix.lower() in SOUND_EXTENSIONS:
            resolved = child.resolve()
            by_theme.setdefault("", []).append(resolved)
            all_files.append(resolved)
    return by_theme, all_files


def resolve_comment_sounds(entries: list[Entry], meme_root: Path, photo_sounds: Path | None,
                           executable: str, rng: random.Random) -> None:
    by_theme, library_all = scan_music_library(meme_root)
    custom_sounds = media_files(photo_sounds, SOUND_EXTENSIONS) if photo_sounds is not None else []
    all_pool = list(dict.fromkeys([*custom_sounds, *library_all]))
    decoded: dict[Path, bytes] = {}
    bags: dict[str, list[Path]] = {}
    last_picked: Path | None = None

    def decode_sound(path: Path) -> bytes:
        resolved = path.resolve()
        if resolved not in decoded:
            try:
                decoded[resolved] = sound_pcm(executable, resolved)
            except RuntimeError:
                decoded[resolved] = b""
        return decoded[resolved]

    def pick_from(pool_key: str, candidates: list[Path], label: str) -> bytes:
        nonlocal last_picked
        available = list(candidates)
        while available:
            bag = bags.get(pool_key)
            if not bag:
                bag = list(available)
                rng.shuffle(bag)
                if len(bag) > 1 and bag[-1] == last_picked:
                    bag[0], bag[-1] = bag[-1], bag[0]
                bags[pool_key] = bag
            choice = bag.pop()
            if choice not in available:
                continue
            if pcm := decode_sound(choice):
                last_picked = choice
                return pcm
            available.remove(choice)
            bags[pool_key] = [p for p in bag if p != choice]
        raise ValueError(f"Không đọc được hiệu ứng âm thanh phù hợp cho {label.lower()}.")

    for item in entries:
        spec = item.entry.get("sound")
        if not isinstance(spec, str) or not spec.strip():
            continue
        spec = spec.strip()
        if spec == "__random__":
            if not all_pool:
                raise ValueError(f"Chưa có tệp âm thanh nào để chọn ngẫu nhiên cho {item.label.lower()}.")
            item.sound_pcm = pick_from("__all__", all_pool, item.label)
        elif spec.startswith("__random__:"):
            group = spec.split(":", 1)[1]
            pool = custom_sounds if group == "custom" else by_theme.get(group, [])
            if not pool:
                raise ValueError(f"Chưa có tệp âm thanh nào trong nhóm '{group}' cho {item.label.lower()}.")
            item.sound_pcm = pick_from(f"group:{group}", pool, item.label)
        else:
            candidate = Path(spec)
            if not candidate.is_absolute():
                candidate = meme_root / candidate
            if not candidate.is_file() or candidate.suffix.lower() not in SOUND_EXTENSIONS:
                raise ValueError(f"Không tìm thấy hiệu ứng âm thanh '{spec}' cho {item.label.lower()}.")
            pcm = decode_sound(candidate)
            if not pcm:
                raise ValueError(f"Không đọc được tệp âm thanh '{candidate.name}' cho {item.label.lower()}.")
            last_picked = candidate.resolve()
            item.sound_pcm = pcm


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
        if entry.get("sound") is not None and not isinstance(entry["sound"], str):
            raise ValueError(f"{label}.sound cần là chuỗi hoặc null.")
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

    sfx_frames = ceil(len(item.sound_pcm) / (2 * SAMPLES_PER_FRAME)) if item.sound_pcm else 0
    max_sfx_frames = round(2.5 * FPS)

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
        tail_frames = max(9, min(sfx_frames, max_sfx_frames)) if sfx_frames else 9
        sfx_start = timeline.frames
        timeline.add(card.frame(len(text)), tail_frames)
        if item.sound_pcm:
            trimmed = trim_fade_pcm(item.sound_pcm, tail_frames)
            if trimmed:
                timeline.sound_events.append((sfx_start, trimmed))
    for index, photo in enumerate(photos):
        frames = round(2.6 * FPS)
        if not text and index == 0 and sfx_frames:
            frames = max(frames, min(sfx_frames, max_sfx_frames))
            trimmed = trim_fade_pcm(item.sound_pcm, frames)
            if trimmed:
                timeline.sound_events.append((timeline.frames, trimmed))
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
        if number > 1:
            timeline.cut_frames.append(timeline.frames)
        display_entry(item, narration, fonts, timeline)
        if item.main and meme:
            frame, pcm, frames = meme
            timeline.cut_frames.append(timeline.frames)
            timeline.clips.append((timeline.frames, Narration(pcm, frames, [])))
            timeline.add(frame, frames)
    return report


def render_video(source: Path, backgrounds: Path, output: Path, voice: str, rate: str,
                 seed: int | None, font: Path | None, font_bold: Path | None,
                 progress: Callable[[str, int], None] | None = None, *,
                 fallback_voice: str | None = None, speech_cache: Path | None = None,
                 meme_theme: str = "", meme_root: Path = MEME_ROOT,
                 photo_sounds: Path | None = None, meme_images: Path | None = None,
                 meme_sounds: Path | None = None, meme_image: Path | None = None,
                 meme_sound: Path | None = None, bgm_file: Path | None = None,
                 bgm_folder: Path | None = None, bgm_random: bool = False,
                 bgm_volume: float = 0.20, transition_sfx: bool = False,
                 silent_on_error: bool = False) -> RenderReport:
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
    chosen_bgm: Path | None = None
    if bgm_file is not None:
        if not bgm_file.is_file() or bgm_file.suffix.lower() not in SOUND_EXTENSIONS:
            raise ValueError(f"Không tìm thấy tệp nhạc nền '{bgm_file.name}'.")
        chosen_bgm = bgm_file.resolve()
    elif bgm_random or bgm_folder is not None:
        bgm_dir = bgm_folder if bgm_folder is not None else (meme_root / "bgm")
        bgm_pool = media_files(bgm_dir, SOUND_EXTENSIONS)
        if not bgm_pool:
            raise ValueError(f"Chưa có tệp nhạc nền phù hợp trong {bgm_dir}.")
        chosen_bgm = rng.choice(bgm_pool)

    resolve_comment_sounds(entries, meme_root, photo_sounds, executable, rng)
    meme = (prepare_meme(meme_theme, meme_root, executable, rng,
                         image_folder=meme_images, sound_folder=meme_sounds,
                         image_file=meme_image, sound_file=meme_sound)
            if meme_theme else None)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="threads-video-", dir=output.parent.resolve()) as temp:
        work = Path(temp)
        timeline = Timeline(work)
        report = asyncio.run(compose(entries, fonts, timeline, voice, rate, executable, progress, speech_cache,
                                     meme, fallback_voice=fallback_voice, silent_on_error=silent_on_error))
        timeline.write()
        timeline.write_srt()
        has_photo_effects = timeline.write_photo_sounds(sounds, executable, rng)
        has_comment_effects = timeline.write_comment_sounds()
        has_transition_effects = timeline.write_transition_sounds(executable) if transition_sfx else False
        crop = (
            f"scale=w='if(gte(dar,{WIDTH}/{HEIGHT}),ceil({HEIGHT}*dar/2)*2,{WIDTH})'"
            f":h='if(gte(dar,{WIDTH}/{HEIGHT}),{HEIGHT},ceil({WIDTH}/dar/2)*2)',"
            f"setsar=1,crop=w={WIDTH}:h={HEIGHT}:x=(iw-ow)/2:y=(ih-oh)/2:exact=1,"
            f"fps={FPS}:start_time=0,eq=brightness=-0.045:saturation=0.85"
        )
        filters = f"[0:V:0]{crop}[bg];[1:v]fps={FPS},format=rgba[cards];[bg][cards]overlay=0:0[out]"
        effect_input = []
        audio_inputs = ["[2:a:0]"]
        audio_weights = ["1"]
        next_input = 3
        if has_photo_effects:
            effect_input.extend(["-i", "photo-sounds.wav"])
            audio_inputs.append(f"[{next_input}:a:0]")
            audio_weights.append("0.35")
            next_input += 1
        if has_comment_effects:
            effect_input.extend(["-i", "comment-sounds.wav"])
            audio_inputs.append(f"[{next_input}:a:0]")
            audio_weights.append("0.85")
            next_input += 1
        duration = timeline.frames / FPS
        if has_transition_effects:
            effect_input.extend(["-i", "transition-sounds.wav"])
            audio_inputs.append(f"[{next_input}:a:0]")
            audio_weights.append("0.65")
            next_input += 1
        if chosen_bgm is not None:
            effect_input.extend(["-stream_loop", "-1", "-i", str(chosen_bgm)])
            fade_out_start = max(0.0, duration - 1.2)
            fade_out_dur = min(1.2, duration)
            filters += (f";[{next_input}:a:0]atrim=0:{duration:.9f},asetpts=PTS-STARTPTS,"
                        f"afade=t=in:st=0:d={min(0.6, duration):.3f},"
                        f"afade=t=out:st={fade_out_start:.9f}:d={fade_out_dur:.3f}[bgm]")
            audio_inputs.append("[bgm]")
            audio_weights.append(f"{max(0.01, min(1.0, bgm_volume)):.2f}")
            next_input += 1
        audio_map = "2:a:0"
        if len(audio_inputs) > 1:
            inputs_str = "".join(audio_inputs)
            weights_str = " ".join(audio_weights)
            filters += (f";{inputs_str}amix=inputs={len(audio_inputs)}:duration=first:weights='{weights_str}':normalize=0,"
                        "alimiter=limit=0.95:level=0:latency=1[audio]")
            audio_map = "[audio]"
        last_error = None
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
