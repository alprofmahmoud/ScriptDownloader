"""Playlist downloads, including the Jellyfin TV-series layout."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Optional, Tuple

import yt_dlp

from ..cli.prompts import Prompter
from ..constants import Status
from ..errors import InputError
from ..history.query_manager import QueryManager
from ..ui.display import DisplayQuery
from ..ui.status_box import show_history_box
from ..utils.validators import resolve_url
from .choices import ChoiceResolver
from .core import DownloadCore
from .models import DownloadChoices, DownloadJob, DownloadPreferences
from .options import DEFAULT_FILENAME_TEMPLATE, build_ydl_options, escape_template

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*]')


def sanitize_for_filesystem(name: str) -> str:
    """Strip characters that are invalid in folder/file names on common filesystems."""
    return _INVALID_FILENAME_CHARS.sub("", name).strip()


@dataclass(frozen=True)
class PlaylistInfo:
    title: Optional[str]
    total: Optional[int]


class PlaylistDownloader:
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

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def fetch_info(url: str) -> PlaylistInfo:
        """Live playlist title and size (flat extraction: no per-video requests)."""
        try:
            with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True}) as ydl:
                info = ydl.extract_info(url, download=False)
            return PlaylistInfo(title=info.get("title"), total=len(info.get("entries", [])))
        except Exception as exc:  # noqa: BLE001
            print(f"Could not fetch playlist info: {exc}")
            return PlaylistInfo(title=None, total=None)

    def _resolve_range(
        self, start: Optional[int], end: Optional[int], total: Optional[int]
    ) -> Tuple[int, int]:
        if start is None:
            start = self._prompter.ask_int("Start playlist video number", default=1, minimum=1)
        if end is None:
            end = self._prompter.ask_int("End playlist video number", default=total, minimum=start)
        if start < 1:
            raise InputError("Start number must be 1 or greater.")
        if end < start:
            raise InputError("End number must be greater than or equal to the start number.")
        return start, end

    def _run(
        self,
        url: str,
        preferences: DownloadPreferences,
        choices: DownloadChoices,
        start: int,
        end: int,
        info: PlaylistInfo,
        relative_template: str,
    ) -> bool:
        options = build_ydl_options(
            choices,
            relative_template=relative_template,
            embed_thumbnail=preferences.embed_thumbnail,
            user_agent=preferences.user_agent,
        )
        options["playliststart"] = start
        options["playlistend"] = end
        job = DownloadJob(
            url=url,
            options=options,
            location=choices.location,
            is_playlist=True,
            playlist_total=info.total,
        )
        return self._core.run(job) == Status.FINISHED

    # ---------------------------------------------------------------- playlist
    def download(
        self,
        url: Optional[str] = None,
        preferences: DownloadPreferences = DownloadPreferences(),
        start: Optional[int] = None,
        end: Optional[int] = None,
    ) -> bool:
        """Download ``start``..``end`` of a playlist into ``<folder>/<playlist title>/``."""
        url = resolve_url(url, self._prompter)
        if url is None:
            return False

        # Fetch live numbers *before* the status box so it never shows "N/A"
        # just because an earlier attempt was interrupted.
        info = self.fetch_info(url)
        show_history_box(
            self._queries, self._display, url,
            kind="playlist", live_title=info.title, live_total=info.total,
        )
        start, end = self._resolve_range(start, end, info.total)

        choices = self._resolver.resolve(preferences)
        template = f"%(playlist_title)s{os.sep}{DEFAULT_FILENAME_TEMPLATE}"
        return self._run(url, preferences, choices, start, end, info, template)

    # ------------------------------------------------------------------ series
    def download_series(
        self,
        url: Optional[str] = None,
        preferences: DownloadPreferences = DownloadPreferences(),
        year: Optional[str] = None,
        season: Optional[int] = None,
        start: Optional[int] = None,
        end: Optional[int] = None,
    ) -> bool:
        """Download a playlist as a TV series in Jellyfin's naming convention::

            Series Name (Year)/Season 01/Series Name (Year) S01E03 - Title.ext
        """
        url = resolve_url(url, self._prompter)
        if url is None:
            return False

        year = year or self._prompter.ask("Series year (e.g. 2021)")
        if not re.fullmatch(r"\d{4}", year):
            raise InputError("Please enter a valid 4-digit year.")
        if season is None:
            season = self._prompter.ask_int("Season number (e.g. 1)", default=1, minimum=1)
        if season < 1:
            raise InputError("Season number must be 1 or greater.")

        info = self.fetch_info(url)
        series_name = sanitize_for_filesystem(info.title or "Unknown Series")
        print(f"Series: {series_name} ({year}), Season {season} — {info.total or 'N/A'} episodes found")
        start, end = self._resolve_range(start, end, info.total)

        choices = self._resolver.resolve(preferences)
        series_label = escape_template(f"{series_name} ({year})")
        template = os.path.join(
            series_label,
            f"Season {season:02d}",
            f"{series_label} S{season:02d}E%(playlist_index)02d - %(title)s.%(ext)s",
        )
        return self._run(url, preferences, choices, start, end, info, template)
