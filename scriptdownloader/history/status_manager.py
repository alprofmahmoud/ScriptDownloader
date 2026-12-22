"""Records download progress in the history.

The JSON shape of the entries is unchanged from the original script, so
existing history files and Supabase rows keep working.

Single video::

    {id, url, video_id, status, location, percent_str, format_id, video_title}

Playlist::

    {id, playlist_url, playlist_title, total_videos, playlist_count,
     percent_playlist, status, videos: [{url, video_id, video_title, status,
     percent_str, format_id, location, playlist_index}]}
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ..constants import Status
from .repository import Entry, HistoryRepository


@dataclass(frozen=True)
class ProgressUpdate:
    """A status change for one video. ``None`` fields leave the stored value as-is."""

    status: str
    location: Optional[str] = None
    percent: Optional[str] = None
    format_id: Optional[str] = None
    title: Optional[str] = None
    video_id: Optional[str] = None


@dataclass(frozen=True)
class PlaylistContext:
    title: Optional[str] = None
    index: Optional[int] = None
    count: Optional[int] = None
    total_videos: Optional[int] = None


class StatusManager:
    def __init__(self, repository: HistoryRepository, throttle_seconds: float = 1.5) -> None:
        self._repo = repository
        self._throttle = throttle_seconds
        self._last_push: Dict[str, float] = {}

    # ------------------------------------------------------------ single video
    def update_status_by_url(self, url: Optional[str], update: ProgressUpdate) -> bool:
        """Update (or create) the history entry of a single video."""
        if not url:
            return False
        # Local read on purpose: this runs on every progress tick, and a cloud
        # round-trip per tick is what used to make the tool feel slow.
        entries = self._repo.read_local()
        entry = next((e for e in entries if e.get("url") == url), None)
        created = entry is None
        if created:
            entry = self._new_single_entry(url, update)
            entries.append(entry)
        else:
            self._merge_single(entry, update)

        saved = self._repo.write_all(entries)
        self._push(entry, key=url, force=created or update.status != Status.DOWNLOADING)
        return saved

    def _new_single_entry(self, url: str, update: ProgressUpdate) -> Entry:
        return {
            "id": self._repo.next_id(),
            "url": url,
            "video_id": update.video_id,
            "status": update.status,
            "location": update.location,
            "percent_str": update.percent or "0%",
            "format_id": update.format_id,
            "video_title": update.title,
        }

    @staticmethod
    def _merge_single(entry: Entry, update: ProgressUpdate) -> None:
        entry["status"] = update.status
        for key, value in (
            ("location", update.location),
            ("percent_str", update.percent),
            ("format_id", update.format_id),
            ("video_title", update.title),
            ("video_id", update.video_id),
        ):
            if value is not None:
                entry[key] = value

    # ---------------------------------------------------------------- playlist
    def update_status_by_url_playlist(
        self,
        playlist_url: Optional[str],
        video_url: Optional[str],
        update: ProgressUpdate,
        playlist: PlaylistContext,
    ) -> bool:
        """Update (or create) a video inside a playlist entry."""
        if not playlist_url or not video_url:
            return False
        entries = self._repo.read_local()
        entry = next((e for e in entries if e.get("playlist_url") == playlist_url), None)
        created = entry is None
        if created:
            entry = self._new_playlist_entry(playlist_url, video_url, update, playlist)
            entries.append(entry)
        else:
            self._merge_playlist(entry, video_url, update, playlist)

        saved = self._repo.write_all(entries)
        self._push(
            entry,
            key=playlist_url,
            force=created or entry.get("status") != Status.DOWNLOADING,
        )
        return saved

    def _new_playlist_entry(
        self,
        playlist_url: str,
        video_url: str,
        update: ProgressUpdate,
        playlist: PlaylistContext,
    ) -> Entry:
        return {
            "id": self._repo.next_id(),
            "playlist_url": playlist_url,
            "playlist_title": playlist.title,
            "total_videos": playlist.total_videos,
            "playlist_count": playlist.count,
            "percent_playlist": None,
            "status": update.status,
            "videos": [self._new_video(video_url, update, playlist)],
        }

    @staticmethod
    def _new_video(video_url: str, update: ProgressUpdate, playlist: PlaylistContext) -> Dict[str, Any]:
        return {
            "url": video_url,
            "video_id": update.video_id,
            "video_title": update.title,
            "status": update.status,
            "percent_str": update.percent or "0%",
            "format_id": update.format_id,
            "location": update.location,
            "playlist_index": playlist.index,
        }

    def _merge_playlist(
        self,
        entry: Entry,
        video_url: str,
        update: ProgressUpdate,
        playlist: PlaylistContext,
    ) -> None:
        for key, value in (
            ("playlist_title", playlist.title),
            ("total_videos", playlist.total_videos),
            ("playlist_count", playlist.count),
        ):
            if value:
                entry[key] = value

        videos: List[Dict[str, Any]] = entry.setdefault("videos", [])
        video = next((v for v in videos if v.get("url") == video_url), None)
        if video is None:
            videos.append(self._new_video(video_url, update, playlist))
        else:
            video["status"] = update.status
            for key, value in (
                ("percent_str", update.percent),
                ("video_title", update.title),
                ("format_id", update.format_id),
                ("location", update.location),
                ("playlist_index", playlist.index),
                ("video_id", update.video_id),
            ):
                if value is not None:
                    video[key] = value
        entry["status"] = self.calculate_playlist_status(videos)

    @staticmethod
    def calculate_playlist_status(videos: List[Dict[str, Any]]) -> str:
        """Overall status of a playlist from the statuses of its videos."""
        if not videos:
            return Status.QUEUED
        statuses = [video.get("status") for video in videos]
        if all(s == Status.FINISHED for s in statuses):
            return Status.FINISHED
        if any(s == Status.DOWNLOADING for s in statuses):
            return Status.DOWNLOADING
        if any(s == Status.ERROR for s in statuses):
            return Status.ERROR
        return Status.QUEUED

    # ------------------------------------------------------------------- cloud
    def _push(self, entry: Entry, key: str, force: bool) -> None:
        """Push one entry to the cloud, throttling repeated ``downloading`` ticks."""
        now = time.monotonic()
        if not force and entry.get("status") == Status.DOWNLOADING:
            if now - self._last_push.get(key, 0.0) < self._throttle:
                return
        self._last_push[key] = now
        self._repo.push(entry, force=force)
