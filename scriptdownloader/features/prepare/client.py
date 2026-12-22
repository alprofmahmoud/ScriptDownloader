"""Everything in this feature that talks to YouTube (through yt-dlp)."""

from __future__ import annotations

import random
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import yt_dlp

from .errors import YouTubeError
from .settings import NetworkOptions

Info = Dict[str, Any]


@dataclass(frozen=True)
class SubtitleChoice:
    kind: str  # "manual" or "auto"  (becomes subtitle_type in meta.json)
    key: str  # language key as yt-dlp lists it, e.g. "en" or "en-US"


def pick_language_key(tracks: Optional[Mapping[str, Any]], lang: str) -> Optional[str]:
    """Exact match first, then prefix match (e.g. 'en' -> 'en-US')."""
    if not tracks:
        return None
    if lang in tracks:
        return lang
    return next((key for key in tracks if key.startswith(lang)), None)


def select_subtitles(info: Info, lang: str) -> Optional[SubtitleChoice]:
    """Prefer manual subtitles; fall back to auto captions; else None."""
    key = pick_language_key(info.get("subtitles"), lang)
    if key:
        return SubtitleChoice("manual", key)
    key = pick_language_key(info.get("automatic_captions"), lang)
    if key:
        return SubtitleChoice("auto", key)
    return None


class YouTubeClient:
    def __init__(self, network: NetworkOptions) -> None:
        self._network = network
        self._fetched_video_before = False

    def _options(self, **extra: Any) -> Dict[str, Any]:
        net = self._network
        options: Dict[str, Any] = {"quiet": True, "no_warnings": True}
        if net.cookies:
            options["cookiefile"] = str(Path(net.cookies).expanduser())
        if net.cookies_from_browser:
            options["cookiesfrombrowser"] = tuple(net.cookies_from_browser.split(":"))
        if net.sleep_requests:
            options["sleep_interval_requests"] = net.sleep_requests
        if net.sleep_interval:
            options["sleep_interval"] = net.sleep_interval
            options["max_sleep_interval"] = max(net.max_sleep_interval, net.sleep_interval)
        options.update(extra)
        return options

    @staticmethod
    def _extract(url: str, options: Dict[str, Any]) -> Info:
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as error:
            raise YouTubeError(str(error)) from error
        if not info:
            raise YouTubeError(f"failed to fetch {url}")
        return info

    def _pause_between_videos(self) -> None:
        net = self._network
        if self._fetched_video_before and net.sleep_interval:
            time.sleep(random.uniform(net.sleep_interval, max(net.max_sleep_interval, net.sleep_interval)))
        self._fetched_video_before = True

    def list_entries(self, url: str) -> Tuple[str, List[Optional[Info]]]:
        """One light request. Returns (playlist_title, entries); a failed entry is None.

        Positions are kept, so entry N is always video number N.
        """
        options = self._options(ignoreerrors=True, skip_download=True, extract_flat="in_playlist")
        info = self._extract(url, options)
        entries = list(info.get("entries") or [info])
        if not any(entries):
            raise YouTubeError("no videos could be fetched")
        return info.get("title") or "video", entries

    def video_info(self, url: str) -> Info:
        """Full info (subtitles, chapters, duration) for ONE video."""
        self._pause_between_videos()
        return self._extract(url, self._options(ignoreerrors=True, skip_download=True))

    def download_subtitles(self, url: str, video_id: str, choice: SubtitleChoice) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            options = self._options(
                skip_download=True,
                subtitleslangs=[choice.key],
                subtitlesformat="vtt",
                writesubtitles=choice.kind == "manual",
                writeautomaticsub=choice.kind == "auto",
                outtmpl=str(Path(tmp) / "%(id)s.%(ext)s"),
            )
            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.download([url])
            except yt_dlp.utils.DownloadError as error:
                raise YouTubeError(f"subtitle download failed: {error}") from error
            files = sorted(Path(tmp).glob(f"{video_id}*.vtt"))
            if not files:
                raise YouTubeError("subtitle download produced no .vtt file")
            return files[0].read_text(encoding="utf-8", errors="replace")
