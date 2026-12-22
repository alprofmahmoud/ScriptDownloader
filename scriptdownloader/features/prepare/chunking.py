"""Turn chapters (or the whole video) into time segments, each with a label.

Rules:
  1. Start from chapters if the video has them, else the whole video is one range.
  2. A range up to `max_min` minutes stays one chunk.
  3. A longer range is cut every `chunk_min` minutes.
  4. A final leftover shorter than `tail_min` minutes merges into the previous piece.
     Example: a 24 min range -> 10 + 14.

Every segment gets a non-empty label (it becomes the section title in the note).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .naming import clean_text, make_labels_unique
from .settings import SplitRules


@dataclass(frozen=True)
class Segment:
    start: float  # seconds
    end: float
    label: str


def split_range(start: float, end: float, rules: SplitRules) -> List[Tuple[float, float]]:
    if end - start <= rules.max_min * 60:
        return [(start, end)]
    step = rules.chunk_min * 60
    pieces: List[Tuple[float, float]] = []
    cursor = start
    while cursor < end:
        pieces.append((cursor, min(cursor + step, end)))
        cursor += step
    if len(pieces) > 1 and pieces[-1][1] - pieces[-1][0] < rules.tail_min * 60:
        _tail_start, tail_end = pieces.pop()
        pieces[-1] = (pieces[-1][0], tail_end)
    return pieces


def _chapter_ranges(chapters: Optional[Sequence[Dict[str, Any]]]) -> List[Tuple[float, float, str]]:
    """Return [(start, end, label)] for valid chapters, with unique labels."""
    ranges = []
    for number, chapter in enumerate(chapters or [], 1):
        start, end = chapter["start_time"], chapter["end_time"]
        if end <= start:
            continue
        label = clean_text(chapter.get("title") or "") or f"Chapter {number}"
        ranges.append((start, end, label))
    labels = make_labels_unique([label for _, _, label in ranges])
    return [(s, e, label) for (s, e, _), label in zip(ranges, labels)]


def _piece_label(base: str, index: int, total: int) -> str:
    if base:
        return f"{base} ({index}/{total})" if total > 1 else base
    return "Full video" if total == 1 else f"Part {index}"


def make_segments(
    chapters: Optional[Sequence[Dict[str, Any]]], duration: Optional[float], last_cue_time: float, rules: SplitRules
) -> Tuple[List[Segment], str]:
    """Return (segments, mode). `mode` goes to meta.json as the `split` value."""
    ranges = _chapter_ranges(chapters)
    if ranges:
        mode = "chapters"
    else:
        ranges = [(0, max(duration or 0, last_cue_time + 1), "")]
        mode = f"{rules.chunk_min:g}min"
    segments = []
    for start, end, label in ranges:
        pieces = split_range(start, end, rules)
        for index, (piece_start, piece_end) in enumerate(pieces, 1):
            segments.append(
                Segment(piece_start, piece_end, _piece_label(label, index, len(pieces)))
            )
    return segments, mode
