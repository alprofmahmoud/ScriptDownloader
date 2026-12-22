"""Single-video downloads: format listing, normal download and re-download by history ID."""

from __future__ import annotations

from typing import Optional

from ..cli.prompts import Prompter
from ..constants import CHANNEL_ENTRY_TYPE, Status
from ..errors import InputError
from ..history.query_manager import QueryManager
from ..history.repository import Entry
from ..ui.display import DisplayQuery
from ..ui.status_box import show_history_box
from ..utils.locations import shorten_path_for_display
from ..utils.validators import resolve_url
from .choices import ChoiceResolver
from .core import DownloadCore
from .models import DownloadJob, DownloadPreferences
from .options import build_ydl_options


def rerun_hint(entry: Entry) -> str:
    """Which command re-runs a playlist-like history entry (it has no single URL to redo)."""
    if entry.get("entry_type") == CHANNEL_ENTRY_TYPE:
        return f"Re-run it with: sdv channel {entry.get('channel_url')}"
    if entry.get("season") is not None:
        return f"Re-run it with: sdv season {entry.get('playlist_url')}"
    return f"Re-run it with: sdv playlist {entry.get('playlist_url')}"


class SingleDownloader:
    def __init__(
        self,
        core: DownloadCore,
        resolver: ChoiceResolver,
        queries: QueryManager,
        display: DisplayQuery,
        prompter: Prompter,
    ) -> None:
        self._core = core
        self._resolver = resolver
        self._queries = queries
        self._display = display
        self._prompter = prompter

    def show_formats(self, url: Optional[str] = None) -> bool:
        """Print the formats the site offers for ``url`` (nothing is downloaded or recorded)."""
        url = resolve_url(url, self._prompter)
        if url is None:
            return False
        job = DownloadJob(
            url=url,
            options={"listformats": True, "skip_download": True},
            track_history=False,
        )
        self._core.run(job)
        return True

    def download(self, url: Optional[str] = None, preferences: DownloadPreferences = DownloadPreferences()) -> bool:
        """Download one video. Returns ``True`` when it finished."""
        url = resolve_url(url, self._prompter)
        if url is None:
            return False

        show_history_box(self._queries, self._display, url)

        # Probe first: it yields the video id for the duplicate check, and the same
        # info is reused by the download so the page is parsed only once.
        video_info = self._core.probe_video_info(url)
        video_id = video_info.get("id") if video_info else None
        if video_id and not preferences.force:
            existing = self._queries.query_by_video_id(video_id)
            if existing:
                location = shorten_path_for_display(existing.get("location") or "unknown location")
                print(
                    f"Already downloaded (video_id={video_id}) — stored at: {location}. "
                    "Skipping download (use --force to download again)."
                )
                return False

        choices = self._resolver.resolve(preferences)
        options = build_ydl_options(
            choices,
            video_info=video_info,
            embed_thumbnail=preferences.embed_thumbnail,
            user_agent=preferences.user_agent,
        )
        job = DownloadJob(url=url, options=options, location=choices.location, preloaded_info=video_info)
        return self._core.run(job) == Status.FINISHED

    def redownload(self, entry_id: int) -> bool:
        """Download again an entry from the history, reusing its stored quality and folder."""
        entry = self._queries.get_entry(entry_id)
        if entry is None:
            raise InputError(f"No history entry with ID {entry_id}.")
        url = entry.get("url")
        if not url:
            raise InputError(f"ID {entry_id} is not a single video. {rerun_hint(entry)}")

        stored_format = entry.get("format_id")
        preferences = DownloadPreferences(
            quality=stored_format if stored_format not in (None, "N/A") else None,
            output=entry.get("location"),
        )
        choices = self._resolver.resolve(preferences)
        options = build_ydl_options(choices)
        job = DownloadJob(url=url, options=options, location=choices.location)
        return self._core.run(job) == Status.FINISHED
