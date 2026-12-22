"""What runs for the channel feature's commands and menu entries."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from ...cli.args import preferences_from_args
from ...errors import InputError
from .modes import DUPLICATES_ASK

if TYPE_CHECKING:
    from ...app import App
    from .downloader import ShowDownloader


def show_downloader(app: "App") -> "ShowDownloader":
    """Wire the downloader from the shared services (heavy imports happen only here)."""
    from .downloader import ShowDownloader

    return ShowDownloader(app.core, app.resolver, app.queries, app.status, app.prompter)


def _show_options(args: argparse.Namespace):
    from .downloader import ShowOptions

    if getattr(args, "specials", False) and getattr(args, "no_specials", False):
        raise InputError("Use either --specials or --no-specials, not both.")
    specials = True if getattr(args, "specials", False) else False if getattr(args, "no_specials", False) else None
    return ShowOptions(
        show_name=args.show_name,
        duplicates=args.duplicates or DUPLICATES_ASK,
        start=getattr(args, "start", None),
        end=getattr(args, "end", None),
        specials=specials,
    )


def season(app: "App", args: argparse.Namespace) -> bool:
    app.begin_session()
    app.warn_if_ffmpeg_missing()
    return show_downloader(app).download_season(args.url, preferences_from_args(args), _show_options(args))


def channel(app: "App", args: argparse.Namespace) -> bool:
    app.begin_session()
    app.warn_if_ffmpeg_missing()
    return show_downloader(app).download_channel(args.url, preferences_from_args(args), _show_options(args))


def season_from_menu(app: "App") -> bool:
    return show_downloader(app).download_season()


def channel_from_menu(app: "App") -> bool:
    return show_downloader(app).download_channel()
