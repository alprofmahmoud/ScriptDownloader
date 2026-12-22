"""WebVTT parsing and grouping of caption lines into timestamped blocks."""
from __future__ import annotations

import html
import re
from collections import deque
from typing import Deque, List, NamedTuple, Optional, Tuple

from .naming import clean_text

_CUE_TIMING = re.compile(r"^(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})\s+-->")
_TAG = re.compile(r"<[^>]+>")
_ROLLING_WINDOW = 4  # auto captions repeat the last lines; skip repeats in this window


class TimedLine(NamedTuple):
    start: float  # seconds
    text: str


def format_time(seconds: float) -> str:
    """MM:SS, or H:MM:SS from one hour up (the format used in meta.json)."""
    total = int(seconds)
    hours, minutes, secs = total // 3600, total % 3600 // 60, total % 60
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def _to_seconds(hours, minutes, seconds, millis) -> float:
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000


def _parse_cues(vtt_text: str) -> List[Tuple[float, List[str]]]:
    """Return [(start_seconds, [raw lines])] for every cue in the file."""
    cues: List[Tuple[float, List[str]]] = []
    start: Optional[float] = None
    lines: List[str] = []
    for raw in vtt_text.splitlines() + [""]:
        timing = _CUE_TIMING.match(raw)
        if timing or not raw.strip():
            if start is not None and lines:
                cues.append((start, lines))
            start, lines = (_to_seconds(*timing.groups()), []) if timing else (None, [])
        elif start is not None:
            lines.append(raw)
    return cues


def parse_vtt(vtt_text: str) -> List[TimedLine]:
    """Return clean TimedLines: tags removed, rolling-caption repeats dropped."""
    recent: Deque[str] = deque(maxlen=_ROLLING_WINDOW)
    result = []
    for start, raw_lines in _parse_cues(vtt_text):
        for raw in raw_lines:
            text = clean_text(html.unescape(_TAG.sub("", raw)))
            if not text or text in recent:
                continue
            result.append(TimedLine(start, text))
            recent.append(text)
    return result


def group_into_blocks(lines: List[TimedLine], gap_seconds: float) -> List[TimedLine]:
    """Join short lines into paragraphs of about `gap_seconds`, one timestamp each."""
    blocks: List[TimedLine] = []
    block_start = 0.0
    parts: List[str] = []
    for start, text in lines:
        if not parts:
            block_start = start
        elif start - block_start >= gap_seconds:
            blocks.append(TimedLine(block_start, " ".join(parts)))
            block_start, parts = start, []
        parts.append(text)
    if parts:
        blocks.append(TimedLine(block_start, " ".join(parts)))
    return blocks
