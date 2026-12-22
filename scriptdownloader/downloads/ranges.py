"""The playlist range prompt, shared by every playlist-like download."""

from __future__ import annotations

from typing import Optional, Tuple

from ..cli.prompts import Prompter
from ..errors import InputError


def resolve_range(
    prompter: Prompter, start: Optional[int], end: Optional[int], total: Optional[int]
) -> Tuple[int, int]:
    """Fill in a missing start/end (flag -> prompt -> default 1..``total``) and validate them."""
    if start is None:
        start = prompter.ask_int("Start playlist video number", default=1, minimum=1)
    if end is None:
        end = prompter.ask_int("End playlist video number", default=total, minimum=start)
    if start < 1:
        raise InputError("Start number must be 1 or greater.")
    if end < start:
        raise InputError("End number must be greater than or equal to the start number.")
    return start, end
