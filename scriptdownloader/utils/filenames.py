"""Characters that no common filesystem accepts in a file or folder name."""

from __future__ import annotations

import re

INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def strip_invalid_chars(name: str) -> str:
    return INVALID_FILENAME_CHARS.sub("", name)
