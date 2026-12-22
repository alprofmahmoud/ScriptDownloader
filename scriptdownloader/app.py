"""Composition root: builds the services and wires them together.

Everything is created lazily (``cached_property``) so a command only pays for
what it uses — e.g. ``sdv history list`` never loads the downloader.
"""

from __future__ import annotations

import shutil
from functools import cached_property

from .prompts import Prompter
from .config import Settings
from .downloads.batch import BatchDownloader
from .downloads.choices import ChoiceResolver
from .downloads.core import DownloadCore
from .downloads.playlist import PlaylistDownloader
from .downloads.single import SingleDownloader
from .downloads.subtitles import SubtitleDownloader
from .history.query_manager import QueryManager
from .history.repository import HistoryRepository
from .history.status_manager import StatusManager
from .history.supabase import SupabaseClient
from .ui.display import DisplayQuery
from .utils.formats import FormatsManager
from .utils.locations import LocationsManager


class App:
    def __init__(self, settings: Settings, prompter: Prompter, *, offline: bool = False) -> None:
        self.settings = settings
        self.prompter = prompter
        self.offline = offline

    # ----------------------------------------------------------------- storage
    @cached_property
    def cloud(self) -> SupabaseClient:
        if self.offline:
            return SupabaseClient("", "", announce_missing=False)
        return SupabaseClient(
            self.settings.supabase_url,
            self.settings.supabase_key,
            self.settings.request_timeout,
        )

    @cached_property
    def history(self) -> HistoryRepository:
        return HistoryRepository(self.settings.history_file, self.cloud)

    @cached_property
    def status(self) -> StatusManager:
        return StatusManager(self.history, self.settings.progress_throttle_seconds)

    @cached_property
    def queries(self) -> QueryManager:
        return QueryManager(self.history)

    # ---------------------------------------------------------------- choices
    @cached_property
    def locations(self) -> LocationsManager:
        return LocationsManager(
            self.settings.locations_file,
            self.settings.download_dir,
            self.prompter,
            self.settings.max_saved_locations,
        )

    @cached_property
    def formats(self) -> FormatsManager:
        return FormatsManager(self.prompter)

    @cached_property
    def resolver(self) -> ChoiceResolver:
        return ChoiceResolver(self.formats, self.locations)

    # ---------------------------------------------------------------- services
    @cached_property
    def display(self) -> DisplayQuery:
        return DisplayQuery()

    @cached_property
    def core(self) -> DownloadCore:
        return DownloadCore(self.status)

    @cached_property
    def single(self) -> SingleDownloader:
        return SingleDownloader(self.core, self.resolver, self.queries, self.display, self.prompter)

    @cached_property
    def playlists(self) -> PlaylistDownloader:
        return PlaylistDownloader(self.core, self.resolver, self.queries, self.display, self.prompter)

    @cached_property
    def subtitles(self) -> SubtitleDownloader:
        return SubtitleDownloader(self.locations, self.prompter)

    @cached_property
    def batch(self) -> BatchDownloader:
        return BatchDownloader(self.core, self.resolver, self.queries, self.display)

    # ----------------------------------------------------------------- session
    def begin_session(self) -> None:
        """Prepare the data folder and sync the local history with the cloud (once per run).

        After this, every duplicate check reads a local file that already
        mirrors Supabase.
        """
        self.settings.ensure_dirs()
        if self.offline:
            print("Cloud sync: skipped (--offline) — using local history only.")
        elif self.history.sync_with_cloud():
            print("Cloud sync: local history is up to date with Supabase.")
        else:
            print("Cloud sync: skipped (offline or not configured) — using local history only.")

    def begin_download_session(self) -> None:
        """What every command that downloads media does first."""
        self.begin_session()
        self.warn_if_ffmpeg_missing()

    @staticmethod
    def warn_if_ffmpeg_missing() -> bool:
        """ffmpeg merges separate video/audio streams (needed by most formats).

        Warn up front instead of letting downloads fail later with a confusing
        yt-dlp error. Returns ``True`` when ffmpeg is available.
        """
        if shutil.which("ffmpeg") is not None:
            return True
        print(
            "⚠️  ffmpeg was not found on this system. Downloads that merge separate "
            "video/audio streams will fail. Install it (Termux: pkg install ffmpeg, "
            "Debian: apt install ffmpeg) or run `sdv doctor`."
        )
        return False
