"""Command-line description of the channel feature (kept light: no yt-dlp import)."""

from __future__ import annotations

from typing import Tuple

from ...cli.model import (
    CHOICE,
    DOWNLOAD_OPTIONS,
    RANGE_OPTIONS,
    TEXT,
    URL,
    Command,
    Option,
    Positional,
)
from .modes import DUPLICATE_MODES, DUPLICATES_ASK

# Season images are saved as poster.jpg next to the videos, so embedding the thumbnail
# in the video file (``--thumbnail``) does not apply here.
_DOWNLOAD_OPTIONS = tuple(option for option in DOWNLOAD_OPTIONS if option.long_flag != "--thumbnail")

_SHOW_OPTIONS: Tuple[Option, ...] = _DOWNLOAD_OPTIONS + (
    Option(("--show-name",), "Show (folder) name; default: the channel name", metavar="NAME", kind=TEXT),
    Option(
        ("--duplicates",), "What to do with videos that were already downloaded",
        metavar="MODE", kind=CHOICE, choices=DUPLICATE_MODES, default=DUPLICATES_ASK,
    ),
)

COMMANDS: Tuple[Command, ...] = (
    Command(
        "season",
        "Download a playlist as one season of its channel (Show/Season NN + NFO)",
        options=_SHOW_OPTIONS + RANGE_OPTIONS,
        positionals=(Positional("url", "Playlist URL (asked for if omitted)", optional=True, kind=URL),),
        examples=(
            "sdv season https://youtube.com/playlist?list=PL... -q 720p",
            "sdv season -q best --duplicates skip   # asks for the URL afterwards",
        ),
    ),
    Command(
        "channel",
        "Download a whole channel: one season per playlist (Show/Season NN + NFO)",
        options=_SHOW_OPTIONS
        + (
            Option(("--specials",), "Also download videos that are in no playlist (Season 00)"),
            Option(("--no-specials",), "Do not download videos that are in no playlist"),
        ),
        positionals=(Positional("url", "Channel URL, e.g. youtube.com/@name (asked for if omitted)", optional=True, kind=URL),),
        examples=("sdv channel https://youtube.com/@name -q 720p --specials --duplicates skip",),
    ),
)
