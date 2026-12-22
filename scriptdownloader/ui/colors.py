"""ANSI colour helpers shared by every piece of terminal output."""

from __future__ import annotations

import os
import re
import sys

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class Color:
    BLUE = "\033[94m"
    GREEN = "\033[92m"
    RED = "\033[91m"
    YELLOW = "\033[93m"
    CYAN = "\033[96m"
    BOLD = "\033[1m"
    RESET = "\033[0m"


def colors_enabled() -> bool:
    """Colours are off for pipes, ``NO_COLOR`` and ``TERM=dumb``."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty() and os.environ.get("TERM") != "dumb"


def colorize(text: object, color: str) -> str:
    if not colors_enabled():
        return str(text)
    return f"{color}{text}{Color.RESET}"


def strip_ansi(text: object) -> str:
    return _ANSI_RE.sub("", str(text))


def visible_length(text: object) -> int:
    """Length of ``text`` as seen on screen (escape codes excluded)."""
    return len(strip_ansi(text))
