"""Records download progress in the history.

The JSON shape of the entries is unchanged from the original script, so
existing history files and Supabase rows keep working.

Single video::

    {id, url, video_id, status, location, percent_str, format_id, video_title}

Playlist::

    {id, playlist_url, playlist_title, total_videos, playlist_count,
     percent_playlist, status, videos: [{url, video_id, video_title, status,
     percent_str, format_id, location, playlist_index}]}

Entries created by the show/season features carry a few optional extra keys
(:data:`ENTRY_EXTRA_KEYS`), and a whole-channel download has one summary entry
with ``entry_type == "channel"``. Entries written before those features existed
simply lack the keys.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from ..constants import CHANNEL_ENTRY_TYPE, Status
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


#: Optional keys a playlist entry can carry when it was downloaded as a show season.
ENTRY_EXTRA_KEYS = ("channel_name", "channel_url", "show_name", "season", "season_dir")


@dataclass(frozen=True)
class PlaylistContext:
    title: Optional[str] = None
    index: Optional[int] = None
    count: Optional[int] = None
    total_videos: Optional[int] = None
    #: Extra details stored on the playlist entry itself (see :data:`ENTRY_EXTRA_KEYS`).
    extras: Mapping[str, Any] = field(default_factory=dict)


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
        if entry is None:
            entry = self._new_single_entry(url, update)
            entries.append(entry)
        else:
            self._merge_single(entry, update)

        force = created or update.status != Status.DOWNLOADING
        return self._save(entries, entry, key=url, force=force)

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
        if entry is None:
            entry = self._new_playlist_entry(playlist_url, video_url, update, playlist)
            entries.append(entry)
        else:
            self._merge_playlist(entry, video_url, update, playlist)

        force = created or entry.get("status") != Status.DOWNLOADING
        return self._save(entries, entry, key=playlist_url, force=force)

    def _new_playlist_entry(
        self,
        playlist_url: str,
        video_url: str,
        update: ProgressUpdate,
        playlist: PlaylistContext,
    ) -> Entry:
        entry: Entry = {
            "id": self._repo.next_id(),
            "playlist_url": playlist_url,
            "playlist_title": playlist.title,
            "total_videos": playlist.total_videos,
            "playlist_count": playlist.count,
            "percent_playlist": None,
            "status": update.status,
            "videos": [self._new_video(video_url, update, playlist)],
        }
        self._apply_extras(entry, playlist.extras)
        return entry

    @staticmethod
    def _apply_extras(entry: Entry, extras: Mapping[str, Any]) -> None:
        for key in ENTRY_EXTRA_KEYS:
            if extras.get(key) is not None:
                entry[key] = extras[key]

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
        self._apply_extras(entry, playlist.extras)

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

    # ----------------------------------------------------- show / season records
    def update_playlist_fields(self, playlist_url: Optional[str], fields: Mapping[str, Any]) -> Optional[Entry]:
        """Merge ``fields`` into an existing playlist entry (e.g. its final status once a
        season is done) and push it right away. ``None`` when the playlist has no entry."""
        if not playlist_url:
            return None
        entries = self._repo.read_local()
        target = next((e for e in entries if e.get("playlist_url") == playlist_url), None)
        if target is None:
            return None
        target.update(fields)
        self._save(entries, target, key=playlist_url, force=True)
        return target

    def upsert_channel_entry(self, channel_url: Optional[str], fields: Mapping[str, Any]) -> Optional[Entry]:
        """Create or update the summary entry of a whole-channel download.

        It holds only a small row per playlist (season and status), never the videos
        themselves — those stay in the per-playlist entries — so it is cheap enough to
        push to Supabase after every season.
        """
        if not channel_url:
            return None
        entries = self._repo.read_local()
        target = next(
            (
                e for e in entries
                if e.get("entry_type") == CHANNEL_ENTRY_TYPE and e.get("channel_url") == channel_url
            ),
            None,
        )
        if target is None:
            target = {
                "id": self._repo.next_id(),
                "entry_type": CHANNEL_ENTRY_TYPE,
                "channel_url": channel_url,
                "status": Status.QUEUED,
            }
            entries.append(target)
        target.update(fields)
        self._save(entries, target, key=channel_url, force=True)
        return target

    # ------------------------------------------------------------------- cloud
    def _save(self, entries: List[Entry], entry: Entry, *, key: str, force: bool) -> bool:
        """Write the local file, then mirror the changed ``entry`` to the cloud."""
        saved = self._repo.write_all(entries)
        self._push(entry, key=key, force=force)
        return saved

    def _push(self, entry: Entry, key: str, force: bool) -> None:
        """Push one entry to the cloud, throttling repeated ``downloading`` ticks."""
        now = time.monotonic()
        if not force and entry.get("status") == Status.DOWNLOADING:
            if now - self._last_push.get(key, 0.0) < self._throttle:
                return
        self._last_push[key] = now
        self._repo.push(entry, force=force)
