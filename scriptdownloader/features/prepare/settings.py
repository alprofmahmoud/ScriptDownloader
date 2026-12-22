"""Everything a `sdv prepare` run needs to know, grouped into small immutable dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet, Optional, Set

from .naming import NamingRules


@dataclass(frozen=True)
class SplitRules:
    """How a time range is cut into chunks (all values in minutes)."""

    chunk_min: float = 10  # piece length when a range must be cut
    max_min: float = 20  # ranges up to this length stay whole
    tail_min: float = 5  # a leftover shorter than this merges into the previous piece

    def __post_init__(self) -> None:
        if self.chunk_min <= 0 or self.max_min <= 0:
            raise ValueError("--chunk-min and --max-chunk-min must be greater than 0")
        if self.tail_min < 0:
            raise ValueError("--min-tail-min cannot be negative")


@dataclass(frozen=True)
class NetworkOptions:
    """Options that help avoid YouTube's 'confirm you're not a bot' check."""

    cookies: Optional[str] = None  # Netscape cookies.txt
    cookies_from_browser: Optional[str] = None  # "firefox" or "chrome:Profile"
    sleep_requests: float = 1.0
    sleep_interval: float = 0
    max_sleep_interval: float = 0


@dataclass(frozen=True)
class PrepareConfig:
    url: str
    course_id: str
    root: Path  # the download folder chosen like for any other download
    lang: str = "en"
    auto_ok: bool = False  # accept auto captions without asking
    force: bool = False  # overwrite videos that already have a meta.json
    only: FrozenSet[int] = frozenset()  # video numbers to process; empty = all
    block_seconds: int = 20  # one timestamp per ~N seconds of text
    split: SplitRules = field(default_factory=SplitRules)
    network: NetworkOptions = field(default_factory=NetworkOptions)
    naming: NamingRules = field(default_factory=NamingRules)

    def __post_init__(self) -> None:
        if self.block_seconds <= 0:
            raise ValueError("--block-seconds must be greater than 0")


def parse_number_set(text: str) -> FrozenSet[int]:
    """``"3,5-7"`` -> ``{3, 5, 6, 7}``. Raises ``ValueError`` on anything else."""
    numbers: Set[int] = set()
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        low, dash, high = part.partition("-")
        try:
            first, last = int(low), int(high) if dash else int(low)
        except ValueError:
            raise ValueError(f"--only: {part!r} is not a number or a range like 3-5") from None
        if first < 1 or last < first:
            raise ValueError(f"--only: {part!r} is not a valid video number or range")
        numbers.update(range(first, last + 1))
    if not numbers:
        raise ValueError("--only: give at least one video number, e.g. 3,5-7")
    return frozenset(numbers)
