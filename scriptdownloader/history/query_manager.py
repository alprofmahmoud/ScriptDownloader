"""Read-side queries over the download history."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Set

from ..constants import CHANNEL_ENTRY_TYPE, Status
from .repository import Entry, HistoryRepository


def _count_finished(videos: Iterable[Dict[str, Any]]) -> int:
    return sum(1 for video in videos if video.get("status") == Status.FINISHED)


class QueryManager:
    def __init__(self, repository: HistoryRepository) -> None:
        self._repo = repository

    def next_id(self) -> int:
        return self._repo.next_id()

    # ------------------------------------------------------------------- by url
    def query_by_url(self, url: Optional[str]) -> Optional[Dict[str, Any]]:
        """Describe what the history knows about ``url`` (single, playlist, or playlist video)."""
        if not url:
            return None
        entries = self._repo.read_all()

        for entry in entries:
            if entry.get("url") == url:
                return {"id": entry.get("id"), "location": entry.get("location")}

        for entry in entries:
            if entry.get("playlist_url") == url:
                videos = entry.get("videos", [])
                return {
                    "id": entry.get("id"),
                    "playlist_title": entry.get("playlist_title"),
                    "total_videos": entry.get("total_videos"),
                    "downloaded_count": _count_finished(videos),
                    "location": next((v.get("location") for v in videos if v.get("location")), None),
                    "is_playlist": True,
                }

        for entry in entries:
            for video in entry.get("videos", []):
                if video.get("url") == url:
                    return {
                        "id": entry.get("id"),
                        "total_videos": entry.get("total_videos"),
                        "location": video.get("location"),
                        "playlist_index": video.get("playlist_index"),
                    }
        return None

    def query_by_video_id(self, video_id: Optional[str]) -> Optional[Dict[str, Any]]:
        return self._repo.find_by_video_id(video_id)

    # ---------------------------------------------------------------- by status
    def query_by_status(self, statuses: Optional[Iterable[str]] = None) -> Dict[str, Any]:
        """Return ``{'entries': [...], 'has_playlist': bool}`` for the given statuses.

        ``statuses=None`` means *every* entry.
        """
        wanted = None if statuses is None else set(statuses)
        matching: List[Dict[str, Any]] = []
        has_playlist = False

        for entry in self._repo.read_all():
            if wanted is not None and entry.get("status") not in wanted:
                continue
            row: Dict[str, Any] = {"id": entry.get("id")}
            is_playlist = "playlist_count" in entry
            if is_playlist:
                row["playlist_url"] = entry.get("playlist_url")
            elif entry.get("entry_type") == CHANNEL_ENTRY_TYPE:
                row["url"] = entry.get("channel_url", "N/A")
            else:
                row["url"] = entry.get("url", "N/A")
            row["status"] = entry.get("status", "N/A")
            row["percent_str"] = entry.get("percent_str", "N/A")
            if is_playlist:
                # Progress shown in the table = videos finished / videos total.
                row["downloaded_count"] = _count_finished(entry.get("videos", []))
                row["playlist_count"] = entry.get("playlist_count")
                row["total_videos"] = entry.get("total_videos")
                has_playlist = True
            matching.append(row)

        return {"entries": matching, "has_playlist": has_playlist}

    # -------------------------------------------------- show / season lookups
    def get_playlist_entry(self, playlist_url: str) -> Optional[Entry]:
        """The saved history entry of a playlist (local file), or ``None``."""
        return next((e for e in self._repo.read_local() if e.get("playlist_url") == playlist_url), None)

    def finished_elsewhere(self, exclude_playlist_url: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
        """``video_id -> summary`` of every video already finished somewhere in the history.

        Videos that are finished inside ``exclude_playlist_url`` itself are left out, so
        re-running a playlist never asks about its own videos again. One local read
        answers a whole playlist (instead of one read per video).
        """
        entries = self._repo.read_local()
        own_finished: Set[str] = set()
        if exclude_playlist_url:
            for entry in entries:
                if entry.get("playlist_url") == exclude_playlist_url:
                    own_finished.update(
                        v.get("video_id") for v in entry.get("videos", [])
                        if v.get("status") == Status.FINISHED and v.get("video_id")
                    )

        found: Dict[str, Dict[str, Any]] = {}
        for entry in entries:
            if exclude_playlist_url and entry.get("playlist_url") == exclude_playlist_url:
                continue
            video_id = entry.get("video_id")
            if video_id and entry.get("status") == Status.FINISHED and video_id not in found:
                found[video_id] = {
                    "id": entry.get("id"),
                    "location": entry.get("location"),
                    "playlist_title": None,
                    "is_playlist_video": False,
                }
            for video in entry.get("videos", []):
                video_id = video.get("video_id")
                if video_id and video.get("status") == Status.FINISHED and video_id not in found:
                    found[video_id] = {
                        "id": entry.get("id"),
                        "location": video.get("location"),
                        "playlist_title": entry.get("playlist_title"),
                        "is_playlist_video": True,
                    }
        return {video_id: info for video_id, info in found.items() if video_id not in own_finished}

    # ------------------------------------------------------------------- by id
    def get_entry(self, entry_id: int) -> Optional[Entry]:
        return next((e for e in self._repo.read_all() if e.get("id") == entry_id), None)

    def delete_entry(self, entry_id: int) -> bool:
        """Delete an entry locally and in the cloud. Returns ``False`` if it does not exist."""
        entries = self._repo.read_all()
        remaining = [e for e in entries if e.get("id") != entry_id]
        if len(remaining) == len(entries):
            return False
        saved = self._repo.write_all(remaining)
        # Without the remote delete the row would reappear on the next cloud read.
        self._repo.delete_remote(entry_id)
        return saved
