from array import array
import asyncio
from base64 import b64decode, b64encode
from dataclasses import dataclass
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
import subprocess
import wave

import edge_tts
from aiohttp import ClientConnectionError, ClientError, ClientResponseError
from edge_tts.exceptions import EdgeTTSException, NoAudioReceived

from .files import write_atomic
from .text import speech_input

FPS = 30
SAMPLE_RATE = 24000
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS
VOICE_NAMES = {
    "vi-VN-HoaiMyNeural": "Hoài My",
    "vi-VN-NamMinhNeural": "Nam Minh",
    "en-US-EmmaMultilingualNeural": "Emma",
}
VOICE_FALLBACKS = {
    "vi-VN-HoaiMyNeural": "vi-VN-NamMinhNeural",
    "vi-VN-NamMinhNeural": "vi-VN-HoaiMyNeural",
    "en-US-EmmaMultilingualNeural": "vi-VN-HoaiMyNeural",
}


class SpeechError(RuntimeError):
    """Edge TTS không tạo được lời đọc cho một đoạn."""


class EmptySpeechError(SpeechError):
    """Yêu cầu Edge TTS kết thúc mà chưa nhận được âm thanh."""


@dataclass
class Narration:
    pcm: bytes
    frames: int
    reveals: list[tuple[int, int]]


def ffmpeg(executable: str, *args: str, cwd: Path | None = None) -> bytes:
    result = subprocess.run(
        [executable, "-hide_banner", "-loglevel", "error", "-nostdin", *args],
        cwd=cwd, capture_output=True, check=False,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"FFmpeg thất bại: {detail or result.returncode}")
    return result.stdout


def spoken_text(text: str) -> str:
    return speech_input(text)[0]


def reveal_points(text: str, timings: list[tuple[float, str]], frames: int,
                  spoken: str = "", ends: list[int] | None = None) -> list[tuple[int, int]]:
    points = {}
    cursor = 0
    folded = (spoken or text).lower()
    for seconds, word in timings:
        if not word:
            continue
        at = folded.find(word.lower(), cursor)
        if at < 0:
            continue
        cursor = at + len(word)
        frame = min(frames - 1, max(0, round(seconds * FPS)))
        points[frame] = ends[cursor - 1] if ends else cursor

    words = list(re.finditer(r"\S+\s*", text))
    threshold = len(spoken.split()) if spoken else len(words)
    if len(points) < max(1, ceil(min(threshold, frames) / 2)):
        words = list(re.finditer(r"\S+\s*", spoken)) if ends else words
        points = {index * frames // len(words): ends[word.end() - 1] if ends else word.end()
                  for index, word in enumerate(words)}
    if points:
        points[max(points)] = len(text)
    result = []
    position = 0
    for frame, end in sorted(points.items()):
        if end > position:
            result.append((frame, end))
            position = end
    return result


async def fetch_speech(text: str, voice: str, rate: str) -> tuple[bytes, list[tuple[float, str]]]:
    for attempt in range(3):
        audio = bytearray()
        timings = []
        try:
            stream = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary",
                                          connect_timeout=10, receive_timeout=20)
            async for event in stream.stream():
                if event["type"] == "audio":
                    audio.extend(event["data"])
                if event["type"] == "WordBoundary":
                    timings.append((event["offset"] / 10_000_000, event["text"]))
            if not audio:
                raise NoAudioReceived("Edge TTS không gửi dữ liệu âm thanh.")
            return bytes(audio), timings
        except (EdgeTTSException, ClientError, TimeoutError, asyncio.TimeoutError, OSError) as exc:
            if attempt == 2:
                name = VOICE_NAMES.get(voice, voice)
                if isinstance(exc, NoAudioReceived):
                    raise EmptySpeechError(
                        f"Edge TTS không trả âm thanh cho giọng {name} ở lần thử cuối."
                    ) from exc
                if isinstance(exc, (ClientConnectionError, TimeoutError, asyncio.TimeoutError, OSError)):
                    raise SpeechError(
                        f"Kết nối đến Edge TTS cho giọng {name} bị gián đoạn hoặc hết thời gian chờ."
                    ) from exc
                if isinstance(exc, ClientResponseError):
                    raise SpeechError(f"Edge TTS trả mã HTTP {exc.status} cho giọng {name}.") from exc
                raise SpeechError(f"Edge TTS gặp lỗi khi tạo giọng {name} ({type(exc).__name__}).") from exc
            await asyncio.sleep(1 + attempt)
    raise AssertionError("Vòng thử Edge TTS kết thúc bất thường.")


def trim_trailing_silence(pcm: bytes, pad_seconds: float = 0.06, threshold: int = 200) -> bytes:
    """Remove trailing Edge TTS silence so post-comment SFX triggers immediately."""
    samples = array("h")
    samples.frombytes(pcm)
    for idx in range(len(samples) - 1, -1, -1):
        if abs(samples[idx]) > threshold:
            keep = min(len(samples), idx + 1 + round(pad_seconds * SAMPLE_RATE))
            if keep < len(samples):
                fade = min(keep, max(1, round(0.015 * SAMPLE_RATE)))
                for j in range(keep - fade, keep):
                    samples[j] = round(samples[j] * ((keep - j) / fade))
                del samples[keep:]
            return samples.tobytes()
    return pcm


def decode_speech(audio: bytes, executable: str) -> bytes:
    result = subprocess.run(
        [executable, "-hide_banner", "-loglevel", "error", "-f", "mp3", "-i", "pipe:0",
         "-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1"],
        input=audio, capture_output=True, check=False,
    )
    if result.returncode != 0 or not result.stdout:
        return b""
    return trim_trailing_silence(result.stdout)


async def synthesize(text: str, voice: str, rate: str, executable: str,
                     cache: Path | None = None) -> Narration:
    spoken, ends = speech_input(text, multilingual=voice.endswith("MultilingualNeural"))
    if not any(char.isalnum() for char in spoken):
        return Narration(b"", FPS, reveal_points(text, [], FPS))

    entry = None
    pcm = b""
    timings = []
    if cache is not None:
        key = json.dumps(["edge-tts-word-v1", voice, rate, spoken], ensure_ascii=False)
        entry = cache / (sha256(key.encode("utf-8")).hexdigest() + ".json")
        try:
            saved = json.loads(entry.read_bytes())
            audio = b64decode(saved["audio"], validate=True)
            timings = [(float(offset), word) for offset, word in saved["timings"]
                       if isinstance(word, str)]
            pcm = decode_speech(audio, executable)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if not pcm:
        audio, timings = await fetch_speech(spoken, voice, rate)
        pcm = decode_speech(audio, executable)
        if pcm and entry is not None:
            try:
                payload = {"audio": b64encode(audio).decode("ascii"), "timings": timings}
                write_atomic(entry, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            except OSError:
                pass
    if not pcm:
        raise RuntimeError("FFmpeg không giải mã được âm thanh do Edge TTS trả về.")
    frames = ceil(len(pcm) / (2 * SAMPLES_PER_FRAME))
    return Narration(pcm, frames, reveal_points(text, timings, frames, spoken, ends))


def write_audio_track(path: Path, clips: list[tuple[int, Narration]], duration: int) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        cursor = 0
        for start, clip in clips:
            byte_offset = start * SAMPLES_PER_FRAME * 2
            wav.writeframesraw(bytes(byte_offset - cursor))
            wav.writeframesraw(clip.pcm)
            cursor = byte_offset + len(clip.pcm)
        wav.writeframesraw(bytes(duration * SAMPLES_PER_FRAME * 2 - cursor))


def mix_layered_audio(events: list[tuple[int, bytes, float]], duration: int) -> bytes:
    """Mix overlapping (start_frame, s16le_pcm, gain) events into a single s16le PCM buffer."""
    total_samples = max(0, duration * SAMPLES_PER_FRAME)
    if not total_samples or not events:
        return b""
    acc = array("i", [0]) * total_samples
    for start_frame, pcm, gain in events:
        offset = max(0, start_frame * SAMPLES_PER_FRAME)
        if offset >= total_samples or not pcm:
            continue
        samples = array("h")
        samples.frombytes(pcm)
        limit = min(len(samples), total_samples - offset)
        for i in range(limit):
            acc[offset + i] += round(samples[i] * gain)
    out = array("h", (max(-32768, min(32767, value)) for value in acc))
    return out.tobytes()


def write_layered_audio_track(path: Path, events: list[tuple[int, bytes, float]], duration: int) -> None:
    mixed = mix_layered_audio(events, duration)
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        wav.writeframesraw(mixed)
