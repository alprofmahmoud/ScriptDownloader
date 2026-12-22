"""Writing chunk files and meta.json (the contract read by the study assistant)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional

from .chunking import Segment
from .naming import NamingRules
from .subtitles import TimedLine, format_time, group_into_blocks

META_FILE = "meta.json"
DEFAULT_CHUNK_GLOB = "chunk*.txt"


@dataclass
class ChunkMeta:
    file: str
    start: str
    end: str
    label: str


@dataclass
class VideoMeta:
    """Field order here is the field order in meta.json."""

    course_id: str
    playlist: str
    video_no: int
    title: str
    url: str
    subtitle_type: str
    split: str
    chunks: List[ChunkMeta] = field(default_factory=list)
    spot_check: Optional[str] = None


def _previous_chunk_files(folder: Path) -> List[Path]:
    """Chunk files left by an earlier run: those the old meta.json lists, plus the default pattern."""
    found = set(folder.glob(DEFAULT_CHUNK_GLOB))
    try:
        previous = json.loads((folder / META_FILE).read_text(encoding="utf-8"))
        for chunk in previous.get("chunks", []):
            name = str(chunk.get("file", ""))
            if name.endswith(".txt") and Path(name).name == name:  # never follow a path out of the folder
                found.add(folder / name)
    except (OSError, ValueError, AttributeError):
        pass
    return [path for path in found if path.is_file()]


def _clear_stale_chunks(folder: Path) -> None:
    for old in _previous_chunk_files(folder):
        old.unlink()


def _chunk_text(title: str, index: int, total: int, segment: Segment, blocks: List[TimedLine]) -> str:
    header = (
        f"Video: {title}\n"
        f"Part {index}/{total} | {format_time(segment.start)} - {format_time(segment.end)}"
        f" | {segment.label}\n---\n"
    )
    body = "\n\n".join(f"[{format_time(b.start)}] {b.text}" for b in blocks)
    return header + body + "\n"


def write_chunks(
    folder: Path,
    title: str,
    segments: List[Segment],
    lines: List[TimedLine],
    block_seconds: float,
    naming: Optional[NamingRules] = None,
) -> List[ChunkMeta]:
    """Write the chunk files and return their ChunkMeta (in time order).

    Lines are assigned to a segment first and grouped afterwards, so a text block
    never straddles two chapters. Segments with no text are dropped.
    """
    naming = naming or NamingRules()
    filled = []
    for segment in segments:
        inside = [line for line in lines if segment.start <= line.start < segment.end]
        blocks = group_into_blocks(inside, block_seconds)
        if blocks:
            filled.append((segment, blocks))
    if not filled:
        return []

    folder.mkdir(parents=True, exist_ok=True)
    _clear_stale_chunks(folder)
    chunks = []
    for index, (segment, blocks) in enumerate(filled, 1):
        name = naming.chunk_file(index)
        (folder / name).write_text(_chunk_text(title, index, len(filled), segment, blocks), encoding="utf-8")
        chunks.append(ChunkMeta(name, format_time(segment.start), format_time(segment.end), segment.label))
    return chunks


def write_meta(folder: Path, meta: VideoMeta) -> Path:
    path = folder / META_FILE
    path.write_text(json.dumps(asdict(meta), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
