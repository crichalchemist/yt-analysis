"""Read captions, choose the right track, and check quotes against them."""

from __future__ import annotations

import html
import re
import unicodedata
from typing import NamedTuple

TIMING = re.compile(r"((?:\d+:)?\d{1,2}:\d{2}\.\d{3})\s*-->")
TAG = re.compile(r"<[^>]*>")
SHORTEST_QUOTE = 6
SCRIPTS_WITHOUT_SPACES = ("CJK", "HIRAGANA", "KATAKANA", "THAI", "LAO", "KHMER", "MYANMAR")


class Line(NamedTuple):
    start: float
    text: str


def _seconds(stamp: str) -> float:
    total = 0.0
    for part in stamp.split(":"):
        total = total * 60 + float(part)
    return round(total, 3)


def parse_vtt(text: str) -> list[Line]:
    """Return one Line per spoken line. Automatic captions repeat each line as they scroll."""
    lines: list[Line] = []
    start = None
    rows = text.splitlines()
    for i, row in enumerate(rows):
        timing = TIMING.match(row.strip())
        if timing:
            start = _seconds(timing.group(1))
            continue
        is_cue_name = i + 1 < len(rows) and "-->" in rows[i + 1]
        spoken = html.unescape(TAG.sub("", row)).strip()
        if start is None or is_cue_name or not spoken:
            continue
        if lines and lines[-1].text == spoken:
            continue
        lines.append(Line(start, spoken))
    return lines


def as_prompt_text(lines: list[Line]) -> str:
    return "\n".join(f"[{clock(line.start)}] {line.text}" for line in lines)


def clock(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def pick_captions(info: dict) -> tuple[str, str] | None:
    """Choose captions in the video's own language, preferring the creator's over automatic ones."""
    creator = [key for key in info.get("subtitles") or {} if key != "live_chat"]
    auto = list(info.get("automatic_captions") or {})
    language = _base(info.get("language") or "")
    originals = [key for key in auto if key.endswith("-orig")]

    if language:
        for key in creator:
            if _base(key) == language:
                return "creator", key
        for key in originals:
            if _base(key) == language:
                return "auto", key
    if originals:
        return "auto", originals[0]
    if language:
        for key in auto:
            if _base(key) == language:
                return "auto", key
    elif len(creator) == 1:
        return "creator", creator[0]
    return None


def _base(language: str) -> str:
    return language.split("-")[0].lower()


def find_quote(lines: list[Line], quote: str, window: str, duration: float) -> float | None:
    """Return when the quote starts, or None if it isn't in that part of the video."""
    wanted = _squash(quote)
    if len(wanted) < SHORTEST_QUOTE:
        return None
    joined = ""
    starts: list[tuple[int, float]] = []
    for line in lines:
        if window == "first_minute" and line.start >= 60:
            continue
        if window == "last_minute" and line.start < duration - 60:
            continue
        starts.append((len(joined), line.start))
        joined += _squash(line.text)
    found = joined.find(wanted)
    if found < 0:
        return None
    return [start for offset, start in starts if offset <= found][-1]


def _squash(text: str) -> str:
    """Drop case, spacing and quote style, so a quote can cross line breaks in any language."""
    straight = text.translate(str.maketrans("‘’“”", "''\"\""))
    return "".join(straight.casefold().split())


def words_per_minute(lines: list[Line], duration: float) -> float | None:
    """Return speaking speed, or None for languages that don't put spaces between words."""
    text = " ".join(line.text for line in lines)
    letters = [ch for ch in text if ch.isalpha()]
    if not letters or not duration:
        return None
    unspaced = sum(unicodedata.name(ch, "").startswith(SCRIPTS_WITHOUT_SPACES) for ch in letters)
    if unspaced > len(letters) / 2:
        return None
    return round(len(text.split()) / (duration / 60), 1)
