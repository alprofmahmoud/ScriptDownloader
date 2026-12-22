"""Command-line description of the prepare feature (kept light: no yt-dlp import)."""

from __future__ import annotations

from typing import Tuple

from ...cli.model import CHOICE, FILE, INT, LOCATION, TEXT, URL, Command, Option, Positional
from .naming import CASES, DEFAULT_CHUNK_TEMPLATE, DEFAULT_LAYOUT_TEMPLATE, DEFAULT_VIDEO_TEMPLATE, PREFIXES

def _float_option(flag: str, help: str, metavar: str) -> Option:
    return Option((flag,), help, metavar=metavar, kind=TEXT, type=float)

_SOURCE_OPTIONS: Tuple[Option, ...] = (
    Option(("--course-id",), "Course ID, keeps its capitalisation in names, e.g. L3-Missing (asked if omitted)", metavar="ID", kind=TEXT),
    Option(("-o", "--output"), "Output folder, chosen like any download folder (asked if omitted)", metavar="DIR", kind=LOCATION),
    Option(("-l", "--lang"), "Subtitle language (default: en)", metavar="CODE", kind=TEXT, default="en"),
    Option(("--only",), "Only these video numbers, e.g. 3,5-7 (default: all)", metavar="LIST", kind=TEXT),
    Option(("--force",), "Redo videos that already have a meta.json (also a manual split)"),
    Option(("--auto",), "Accept auto-generated subtitles without asking"),
    Option(("--block-seconds",), "One timestamp per about N seconds of text (default: 20)", metavar="N", kind=INT, type=int),
)

_SPLIT_OPTIONS: Tuple[Option, ...] = (
    _float_option("--chunk-min", "Piece length in minutes when a range must be cut (default: 10)", "MIN"),
    _float_option("--max-chunk-min", "Ranges up to this many minutes stay whole (default: 20)", "MIN"),
    _float_option("--min-tail-min", "A shorter leftover merges into the previous piece (default: 5)", "MIN"),
)

_NETWORK_OPTIONS: Tuple[Option, ...] = (
    Option(("--cookies",), "Netscape cookies.txt (fixes the 'not a bot' error)", metavar="FILE", kind=FILE),
    Option(("--cookies-from-browser",), "Read cookies from a browser: firefox, chrome, or chrome:Profile", metavar="BROWSER", kind=TEXT),
    _float_option("--sleep-requests", "Seconds between YouTube requests (default: 1)", "SEC"),
    _float_option("--sleep-interval", "Minimum seconds between videos (default: off)", "SEC"),
    _float_option("--max-sleep-interval", "Maximum seconds between videos", "SEC"),
)

_NAMING_OPTIONS: Tuple[Option, ...] = (
    Option(
        ("--name-template",),
        f"Folder/note name of a video; {{course}} {{no}} {{title}} {{playlist}} (default: {DEFAULT_VIDEO_TEMPLATE})",
        metavar="TEMPLATE", kind=TEXT,
    ),
    Option(
        ("--layout",),
        f"Folders under the output folder; {{course}} {{playlist}} (default: {DEFAULT_LAYOUT_TEMPLATE})",
        metavar="TEMPLATE", kind=TEXT,
    ),
    Option(("--chunk-name",), f"Chunk file name without .txt; {{n}} (default: {DEFAULT_CHUNK_TEMPLATE})", metavar="TEMPLATE", kind=TEXT),
    Option(("--separator",), "Character that joins the words of a title (default: -)", metavar="CHAR", kind=TEXT),
    Option(("--case",), "Letter case of titles", metavar="CASE", kind=CHOICE, choices=CASES),
    Option(("--lecture-prefix",), "What to do with a leading 'Lecture 3:' in titles", metavar="MODE", kind=CHOICE, choices=PREFIXES),
    Option(("--max-title-length",), "Longest title part of a name (default: 120)", metavar="N", kind=INT, type=int),
    Option(("--save-rules",), "Save the naming rules of this command line for future runs (without a URL: only save)"),
    Option(("--show-rules",), "Print the naming rules that would be used, with an example, and exit"),
    Option(("--reset-rules",), "Forget the saved naming rules (back to the defaults) and exit"),
)

COMMANDS: Tuple[Command, ...] = (
    Command(
        "prepare",
        "Turn a video's subtitles into timestamped chunk files + meta.json for study notes",
        options=_SOURCE_OPTIONS + _SPLIT_OPTIONS + _NETWORK_OPTIONS + _NAMING_OPTIONS,
        positionals=(Positional("url", "Playlist or video URL (asked for if omitted)", optional=True, kind=URL),),
        examples=(
            "sdv prepare https://youtube.com/playlist?list=PL... --course-id L3-Missing",
            "sdv prepare --course-id L3-Missing -o ~/Study --auto   # asks for the URL afterwards",
            "sdv prepare --name-template '{course}_{no:03d}_{title}' --separator _ --save-rules",
            "sdv prepare --show-rules",
        ),
    ),
)
