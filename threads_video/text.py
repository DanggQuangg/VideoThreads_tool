from functools import lru_cache
import json
from pathlib import Path
import re

import regex

GRAPHEME = regex.compile(r"\X")
PICTOGRAPH = regex.compile(r"\p{Extended_Pictographic}|\p{Regional_Indicator}|\u20e3")
KEYCAP = re.compile(r"([0-9#*])[\ufe0e\ufe0f]?\u20e3")
EMOTICON = re.compile(r"""[:;=][-^']?[()]+(?![\w()])|(?<!\w)[:;=][-^']?[dDpP](?!\w)""")
INVISIBLE = re.compile(r"[\u200c-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ufe0e\ufe0f\U000e0020-\U000e007f]")
WORD = re.compile(r"(?<![@#\w])\w+")
PAUSES = re.compile(r"[.,!?;:…。！？、]+")
SPACES = re.compile(r"\s+")
ENGLISH_WORDS = {
    "cmt": "comment",
    "comment": "comment",
    "fl": "follow",
    "follow": "follow",
    "sub": "subscribe",
    "subscribe": "subscribe",
    "crush": "crush",
    "like": "like",
    "share": "share",
}


@lru_cache(maxsize=1)
def teencode() -> dict[str, str]:
    return json.loads(Path(__file__).with_name("teencode.json").read_text(encoding="utf-8"))


def speech_input(original: str, *, multilingual: bool = False) -> tuple[str, list[int]]:
    text = original
    ends = list(range(1, len(text) + 1))
    dictionary = teencode()
    if multilingual:
        dictionary = dictionary | ENGLISH_WORDS

    def replace(matches, word_for) -> None:
        nonlocal text, ends
        parts, positions, start = [], [], 0
        for match in matches:
            left, right = match.span()
            value = word_for(match)
            parts.extend((text[start:left], value))
            positions.extend(ends[start:left])
            positions.extend([ends[right - 1]] * len(value))
            start = right
        parts.append(text[start:])
        positions.extend(ends[start:])
        text, ends = "".join(parts), positions

    replace(EMOTICON.finditer(text), lambda _: " ")
    replace(KEYCAP.finditer(text), lambda match: match[1])
    pictographs = (match for match in GRAPHEME.finditer(text) if PICTOGRAPH.search(match[0]))
    replace(pictographs, lambda _: " ")
    replace(INVISIBLE.finditer(text), lambda _: "")
    text = text.replace("\u200b", " ")

    def expand(match) -> str:
        token = match[0]
        key = token.lower()
        value = dictionary[key]
        if key == "k" and re.search(r"\d\s+$", text[:match.start()]):
            return token
        return value.capitalize() if value != token and token[0].isupper() else value

    replace((match for match in WORD.finditer(text) if match[0].lower() in dictionary), expand)
    replace(PAUSES.finditer(text), lambda _: " ")
    replace(SPACES.finditer(text), lambda _: " ")
    first = len(text) - len(text.lstrip())
    last = len(text.rstrip())
    return text[first:last], ends[first:last]
