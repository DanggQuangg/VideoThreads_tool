from datetime import datetime, timedelta, timezone
from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path
import re

from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps
import uharfbuzz

from .text import GRAPHEME, PICTOGRAPH

WIDTH, HEIGHT = 1080, 1920
CARD_X, BODY_X = 26, 68
BODY_WIDTH = WIDTH - 2 * BODY_X
TEXT_TOP, FOOTER, MARGIN = 182, 110, 26
BODY_HEIGHT = HEIGHT - 2 * MARGIN - TEXT_TOP - FOOTER
INK, SECONDARY, ACCENT = "#171a20", "#555d6b", "#305b50"
COUNTERS = {"likes": "tim", "replies": "phản hồi", "reposts": "đăng lại",
            "quotes": "trích dẫn", "shares": "chia sẻ", "views": "lượt xem"}


@lru_cache(maxsize=1)
def emoji_font():
    path = Path(__file__).with_name("studio") / "static" / "NotoColorEmoji.ttf"
    data = path.read_bytes()
    return uharfbuzz.Font(uharfbuzz.Face(data)), TTFont(BytesIO(data))


@lru_cache(maxsize=384)
def emoji_images(cluster: str, size: int) -> tuple[Image.Image, ...]:
    shaper, font = emoji_font()
    buffer = uharfbuzz.Buffer()
    buffer.add_str(cluster)
    buffer.guess_segment_properties()
    uharfbuzz.shape(shaper, buffer)
    bitmaps = font["CBDT"].strikeData[0]
    images = []
    for info in buffer.glyph_infos:
        glyph = bitmaps.get(font.getGlyphName(info.codepoint))
        if glyph is not None:
            with Image.open(BytesIO(glyph.imageData)) as image:
                images.append(contain(image.convert("RGBA"), (round(size * 1.2), round(size * 1.04))))
    return tuple(images)


class TextFont:
    def __init__(self, path: str, size: int):
        self.font = ImageFont.truetype(path, size)
        self.size = size
        self.ascent = self.font.getmetrics()[0]
        self.line_height = round(size * 1.33)
        self.icon_gap = max(1, round(size * .04))

    def runs(self, text: str):
        start = 0
        if PICTOGRAPH.search(text):
            for cluster in GRAPHEME.finditer(text):
                if not PICTOGRAPH.search(cluster[0]):
                    continue
                icons = emoji_images(cluster[0], self.size)
                if icons:
                    if start < cluster.start():
                        yield text[start:cluster.start()]
                    yield from icons
                    start = cluster.end()
        if start < len(text):
            yield text[start:]

    def getlength(self, text: str) -> float:
        return sum(self.font.getlength(part) if isinstance(part, str) else part.width + self.icon_gap
                   for part in self.runs(text))

    def draw(self, surface: Image.Image, xy: tuple[int, int], text: str, ink: str) -> None:
        x, y = xy
        baseline = y + self.ascent
        draw = ImageDraw.Draw(surface)
        for part in self.runs(text):
            if isinstance(part, str):
                draw.text((x, baseline), part, font=self.font, fill=ink, anchor="ls")
                x += self.font.getlength(part)
            else:
                icon_y = y + (self.line_height - part.height) // 2
                surface.alpha_composite(part, (round(x), icon_y))
                x += part.width + self.icon_gap


class Fonts:
    def __init__(self, regular: Path | None, bold: Path | None):
        system_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        self.regular = str(regular) if regular else self.find([
            system_fonts / "arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf", "DejaVuSans.ttf",
        ])
        self.bold = str(bold) if bold else self.find([
            system_fonts / "arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf", self.regular,
        ])
        self.heading = TextFont(self.bold, 40)
        self.subtitle = TextFont(self.bold, 39)
        self.detail = ImageFont.truetype(self.regular, 29)
        self.label = ImageFont.truetype(self.bold, 26)

    @staticmethod
    def find(candidates) -> str:
        for candidate in candidates:
            try:
                ImageFont.truetype(str(candidate), 29)
            except OSError:
                continue
            return str(candidate)
        raise RuntimeError("Không tìm thấy font hỗ trợ tiếng Việt. Hãy chọn --font và --font-bold.")


def line_spans(text: str, font: TextFont, width: int) -> list[tuple[int, int]]:
    lines = []
    offset = 0
    for paragraph in text.split("\n"):
        start = end = None
        for word in re.finditer(r"\S+", paragraph):
            if start is not None and font.getlength(paragraph[start:word.end()]) > width:
                lines.append((offset + start, offset + end))
                start = None
            if start is None:
                start = word.start()
            if font.getlength(paragraph[start:word.end()]) > width:
                for cluster in GRAPHEME.finditer(paragraph, pos=start, endpos=word.end()):
                    if cluster.start() > start and font.getlength(paragraph[start:cluster.end()]) > width:
                        lines.append((offset + start, offset + cluster.start()))
                        start = cluster.start()
            end = word.end()
        lines.append((offset + start, offset + end) if start is not None else (offset, offset))
        offset += len(paragraph) + 1
    return lines if text else []


def layout_text(text: str, fonts: Fonts, main: bool) -> tuple[TextFont, list[list[tuple[int, int]]]]:
    for size in (46, 40, 34, 29, 25) if main else (46,):
        font = TextFont(fonts.regular, size)
        lines = line_spans(text, font, BODY_WIDTH)
        per_page = BODY_HEIGHT // font.line_height
        if len(lines) <= per_page:
            return font, [lines]
    return font, [lines[i:i + per_page] for i in range(0, len(lines), per_page)]


def shorten(text: str, font, width: int) -> str:
    if font.getlength(text) <= width:
        return text
    parts = GRAPHEME.findall(text)
    while parts and font.getlength("".join(parts) + "…") > width:
        parts.pop()
    return "".join(parts).rstrip() + "…"


def contain(image: Image.Image, bounds: tuple[int, int]) -> Image.Image:
    scale = min(bounds[0] / image.width, bounds[1] / image.height)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.Resampling.LANCZOS)


def read_image(path: Path) -> Image.Image:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGBA")
        image.thumbnail((2160, 3840), Image.Resampling.LANCZOS)
        return image


def photo_frame(photo: Image.Image) -> Image.Image:
    image = contain(photo, (WIDTH - 28, HEIGHT - 32))
    canvas = Image.new("RGBA", (WIDTH, HEIGHT))
    canvas.alpha_composite(image, ((WIDTH - image.width) // 2, (HEIGHT - image.height) // 2))
    return canvas


class Card:
    def __init__(self, entry: dict, text: str, lines: list[tuple[int, int]], body_font: TextFont,
                 photo: Image.Image | None, avatar: Image.Image | None, label: str, fonts: Fonts):
        self.text, self.lines, self.body_font = text, lines, body_font
        body_height = len(lines) * body_font.line_height
        photo_y = TEXT_TOP + body_height + 20
        height = TEXT_TOP + body_height + FOOTER + (photo.height + 20 if photo else 0)
        self.top = max(MARGIN, min(230, (HEIGHT - height) // 2 - 140))
        self.shell = Image.new("RGBA", (WIDTH, HEIGHT))
        draw = ImageDraw.Draw(self.shell)
        bottom = self.bottom = self.top + height
        self.subtitle_font = fonts.subtitle
        draw.rounded_rectangle((CARD_X, self.top + 12, WIDTH - CARD_X, bottom + 12), 40, fill=(8, 16, 23, 84))
        draw.rounded_rectangle((CARD_X, self.top, WIDTH - CARD_X, bottom), 40, fill="white")
        draw.rectangle((BODY_X, self.top + 41, BODY_X + 29, self.top + 45), fill=ACCENT)
        draw.text((BODY_X + 46, self.top + 43), label, font=fonts.label, fill=ACCENT, anchor="lm")

        author = entry.get("author") or {}
        name = (author.get("name") or author.get("username") or "Người dùng Threads").lstrip("@")
        name = name or "Người dùng Threads"
        avatar_y = self.top + 70
        if avatar:
            icon = ImageOps.fit(avatar, (76, 76), method=Image.Resampling.LANCZOS)
            mask = Image.new("L", icon.size)
            ImageDraw.Draw(mask).ellipse((0, 0, 75, 75), fill=255)
            icon.putalpha(ImageChops.multiply(mask, icon.getchannel("A")))
            self.shell.alpha_composite(icon, (BODY_X, avatar_y))
        else:
            draw.ellipse((BODY_X, avatar_y, BODY_X + 76, avatar_y + 76), fill="#e3ede8")
            fonts.heading.draw(self.shell, (BODY_X + 24, avatar_y + 13), GRAPHEME.match(name)[0].upper(), ACCENT)

        timestamp = entry.get("created_at")
        if timestamp:
            try:
                date = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                local = date.astimezone(timezone(timedelta(hours=7))) if date.tzinfo else date
                timestamp = local.strftime("%H:%M · %d/%m/%Y" if len(timestamp) > 10 else "%d/%m/%Y")
            except ValueError:
                pass
        name_x = BODY_X + 98
        fonts.heading.draw(self.shell, (name_x, avatar_y - 4 if timestamp else avatar_y + 10),
                           shorten(name, fonts.heading, BODY_WIDTH - 98), INK)
        if timestamp:
            draw.text((name_x, avatar_y + 60), shorten(timestamp, fonts.detail, BODY_WIDTH - 98),
                      font=fonts.detail, fill=SECONDARY, anchor="lm")

        if photo:
            self.shell.alpha_composite(photo, ((WIDTH - photo.width) // 2, self.top + photo_y))

        metrics = entry.get("metrics") or {}
        counters = [f"{metrics[key]:,}".replace(",", ".") + f" {title}"
                    for key, title in COUNTERS.items() if metrics.get(key) is not None]
        if counters:
            footer_y = bottom - 89
            draw.line((BODY_X, footer_y, BODY_X + BODY_WIDTH, footer_y), fill="#e4e8e7", width=2)
            rows = [counters[0]]
            for counter in counters[1:]:
                joined = rows[-1] + "   ·   " + counter
                if fonts.detail.getlength(joined) <= BODY_WIDTH:
                    rows[-1] = joined
                else:
                    rows.append(counter)
            for index, row in enumerate(rows[:2]):
                y = footer_y + (40 if len(rows) == 1 else 26 + index * 33)
                draw.text((BODY_X, y), shorten(row, fonts.detail, BODY_WIDTH),
                          font=fonts.detail, fill=SECONDARY, anchor="lm")

    def frame(self, visible: int, caption: str = "") -> Image.Image:
        surface = self.shell.copy()
        for i, (start, end) in enumerate(self.lines):
            if start >= visible:
                break
            self.body_font.draw(surface, (BODY_X, self.top + TEXT_TOP + i * self.body_font.line_height),
                                self.text[start:min(end, visible)], INK)
        if caption:
            font = self.subtitle_font
            lines = [caption[start:end] for start, end in line_spans(caption, font, BODY_WIDTH - 52)]
            bottom = HEIGHT - 115
            top = bottom - len(lines) * font.line_height - 28
            if top > self.bottom + 20:
                width = max(font.getlength(line) for line in lines) + 50
                center = WIDTH // 2
                ImageDraw.Draw(surface).rounded_rectangle((center - width / 2, top, center + width / 2, bottom),
                                                          22, fill=(14, 18, 24, 235))
                for index, line in enumerate(lines):
                    font.draw(surface, (round(center - font.getlength(line) / 2),
                                        top + 14 + index * font.line_height), line, "white")
        return surface
