"""The vocabulary used to describe the command line.

Kept separate from :mod:`scriptdownloader.cli.spec` so features can describe their
own commands with these building blocks without importing the (feature-aware)
spec — which would be a circular import.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional, Tuple

from ..utils.formats import quality_descriptions

# What kind of value an option/positional takes (drives shell completion).
NONE = "none"
TEXT = "text"
INT = "int"
FILE = "file"
DIR = "dir"
LOCATION = "location"  # a folder: saved locations + directories
CHOICE = "choice"
ID = "id"  # a history ID
URL = "url"


@dataclass(frozen=True)
class Option:
    flags: Tuple[str, ...]
    help: str
    metavar: Optional[str] = None  # None => boolean flag
    kind: str = NONE
    choices: Optional[Mapping[str, str]] = None  # value -> description
    type: Optional[type] = None
    default: Any = None

    @property
    def takes_value(self) -> bool:
        return self.metavar is not None

    @property
    def long_flag(self) -> str:
        return max(self.flags, key=lambda flag: (flag.startswith("--"), len(flag)))

    @property
    def dest(self) -> str:
        return self.long_flag.lstrip("-").replace("-", "_")


@dataclass(frozen=True)
class Positional:
    name: str
    help: str
    optional: bool = False
    kind: str = TEXT
    choices: Optional[Mapping[str, str]] = None
    type: Optional[type] = None


@dataclass(frozen=True)
class Command:
    name: str
    help: str
    options: Tuple[Option, ...] = ()
    positionals: Tuple[Positional, ...] = ()
    subcommands: Tuple["Command", ...] = ()
    examples: Tuple[str, ...] = ()
    hidden: bool = False
    #: For groups: the subcommand that runs when none is given (its options are accepted too).
    default: Optional[str] = None

    @property
    def is_group(self) -> bool:
        return bool(self.subcommands)


# --------------------------------------------------------------------- shared
COMMON_OPTIONS: Tuple[Option, ...] = (
    Option(("--offline",), "Skip Supabase; use the local history only"),
    Option(("-y", "--yes"), "Never prompt: use defaults and answer yes"),
    Option(("--debug",), "Show full tracebacks on errors"),
)

ROOT_OPTIONS: Tuple[Option, ...] = (
    Option(("-h", "--help"), "Show help and exit"),
    Option(("-V", "--version"), "Show the version and exit"),
)

QUALITY_OPTION = Option(
    ("-q", "--quality"),
    "Quality preset (asked if omitted)",
    metavar="QUALITY",
    kind=CHOICE,
    choices=quality_descriptions(),
)

DOWNLOAD_OPTIONS: Tuple[Option, ...] = (
    QUALITY_OPTION,
    Option(("-f", "--format"), "Raw yt-dlp format ID/selector (overrides --quality)", metavar="SELECTOR", kind=TEXT),
    Option(("-o", "--output"), "Destination folder (asked if omitted)", metavar="DIR", kind=LOCATION),
    Option(("-t", "--thumbnail"), "Embed the video thumbnail in the file"),
    Option(("-A", "--mobile-ua"), "Send a mobile browser User-Agent"),
    Option(("-U", "--user-agent"), "Send a custom User-Agent", metavar="STRING", kind=TEXT),
)

RANGE_OPTIONS: Tuple[Option, ...] = (
    Option(("-s", "--start"), "First playlist video number (default 1)", metavar="N", kind=INT, type=int),
    Option(("-e", "--end"), "Last playlist video number (default: all)", metavar="N", kind=INT, type=int),
)

URL_POSITIONAL = Positional("url", "Video URL (asked for if omitted)", optional=True, kind=URL)
