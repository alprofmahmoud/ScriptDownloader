"""Maps parsed command lines onto :class:`~scriptdownloader.app.App` operations.

Each handler returns ``True`` on success; :func:`run` turns that into an exit code.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from ..app import App
from ..config import Settings
from ..constants import MOBILE_USER_AGENT, Status
from ..downloads.models import DownloadPreferences
from ..errors import InputError
from .prompts import Prompter

Handler = Callable[[App, argparse.Namespace], bool]

STATUS_FILTERS = {
    "incomplete": Status.INCOMPLETE,
    "finished": (Status.FINISHED,),
    "error": (Status.ERROR,),
    "downloading": (Status.DOWNLOADING,),
    "all": None,
}


def preferences_from_args(args: argparse.Namespace) -> DownloadPreferences:
    user_agent = getattr(args, "user_agent", None)
    if not user_agent and getattr(args, "mobile_ua", False):
        user_agent = MOBILE_USER_AGENT
    return DownloadPreferences(
        quality=getattr(args, "format", None) or getattr(args, "quality", None),
        output=getattr(args, "output", None),
        embed_thumbnail=getattr(args, "thumbnail", False),
        user_agent=user_agent,
        force=getattr(args, "force", False),
    )


# ------------------------------------------------------------------- downloads
def _get(app: App, args: argparse.Namespace) -> bool:
    app.begin_session()
    app.warn_if_ffmpeg_missing()
    return app.single.download(args.url, preferences_from_args(args))


def _formats(app: App, args: argparse.Namespace) -> bool:
    return app.single.show_formats(args.url)


def _subs(app: App, args: argparse.Namespace) -> bool:
    return app.subtitles.download(args.url, lang=args.lang, prefer_auto=args.auto, output=args.output)


def _playlist(app: App, args: argparse.Namespace) -> bool:
    app.begin_session()
    app.warn_if_ffmpeg_missing()
    return app.playlists.download(args.url, preferences_from_args(args), start=args.start, end=args.end)


def _series(app: App, args: argparse.Namespace) -> bool:
    app.begin_session()
    app.warn_if_ffmpeg_missing()
    return app.playlists.download_series(
        args.url, preferences_from_args(args),
        year=args.year, season=args.season, start=args.start, end=args.end,
    )


def _batch(app: App, args: argparse.Namespace) -> bool:
    app.begin_session()
    app.warn_if_ffmpeg_missing()
    queue_file = Path(args.file).expanduser() if args.file else app.settings.pending_urls_file
    return app.batch.run(
        queue_file, preferences_from_args(args), ask_each=args.ask_each, list_formats=args.list_formats
    )


# --------------------------------------------------------------------- history
def _history_list(app: App, args: argparse.Namespace) -> bool:
    app.begin_session()
    status = getattr(args, "status", None) or "incomplete"
    result = app.queries.query_by_status(STATUS_FILTERS[status])
    limit = getattr(args, "limit", None)
    if limit is not None:
        if limit < 1:
            raise InputError("--limit must be 1 or greater.")
        result["entries"] = result["entries"][-limit:]
    title = f"History — {status}"
    if getattr(args, "no_pager", False):
        app.display.show_downloads_table(result)
    else:
        app.display.page_downloads_table(result, title=title)
    return True


def _history_redo(app: App, args: argparse.Namespace) -> bool:
    app.begin_session()
    app.warn_if_ffmpeg_missing()
    return app.single.redownload(args.id)


def _history_rm(app: App, args: argparse.Namespace) -> bool:
    app.begin_session()
    if app.queries.get_entry(args.id) is None:
        raise InputError(f"No history entry with ID {args.id}.")
    if not args.yes and not app.prompter.confirm(f"Delete history entry {args.id}?"):
        print("Cancelled. (Use -y to skip the confirmation.)")
        return False
    app.queries.delete_entry(args.id)
    print(f"Deleted history entry {args.id}.")
    return True


def _history_sync(app: App, args: argparse.Namespace) -> bool:
    app.settings.ensure_dirs()
    if app.history.sync_with_cloud():
        print("Cloud sync: local history is up to date with Supabase.")
        return True
    print("Cloud sync failed: offline or Supabase is not configured. Run `sd doctor`.")
    return False


def _history_export(app: App, args: argparse.Namespace) -> bool:
    app.settings.ensure_dirs()
    destination = Path(args.file).expanduser() if args.file else Path(f"sd-history-{time.strftime('%Y%m%d-%H%M%S')}.json")
    count = app.history.export_to(destination)
    print(f"Exported {count} entries to {destination.resolve()}")
    return True


def _menu(app: App, args: argparse.Namespace) -> bool:
    from ..ui.menus.builder import MenuBuilder

    app.begin_session()
    app.warn_if_ffmpeg_missing()
    MenuBuilder(app).build().run()
    return True


HANDLERS: Dict[Tuple[str, Optional[str]], Handler] = {
    ("get", None): _get,
    ("formats", None): _formats,
    ("subs", None): _subs,
    ("playlist", None): _playlist,
    ("series", None): _series,
    ("batch", None): _batch,
    ("history", None): _history_list,  # bare `sd history` == `sd history list`
    ("history", "list"): _history_list,
    ("history", "redo"): _history_redo,
    ("history", "rm"): _history_rm,
    ("history", "sync"): _history_sync,
    ("history", "export"): _history_export,
    ("menu", None): _menu,
}


def run(args: argparse.Namespace, settings: Settings) -> int:
    interactive = sys.stdin.isatty() and sys.stdout.isatty() and not args.yes
    app = App(settings, Prompter(interactive=interactive), offline=args.offline)
    handler = HANDLERS[(args.command, getattr(args, "subcommand", None))]
    return 0 if handler(app, args) else 1
