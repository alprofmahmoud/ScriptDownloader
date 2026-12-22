"""Persistence for the download history: a local JSON file mirrored to Supabase.

* The local file is always written and is what the tool falls back to offline.
* Supabase is the source of truth shared between devices; it is read first and
  synced once per session (:meth:`HistoryRepository.sync_with_cloud`).

Safety properties (the history is the user's long-term record):
* writes are atomic (temp file + ``os.replace``) and lock-protected;
* a corrupt file is moved aside, never silently overwritten;
* a ``.bak`` copy is taken before each cloud merge.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from filelock import FileLock

from ..errors import HistoryError
from .supabase import SupabaseClient

Entry = Dict[str, Any]


def _merge_by_id(local: List[Entry], cloud_rows: List[Dict[str, Any]]) -> List[Entry]:
    """Local and cloud entries together, ordered by id; the cloud wins on conflicts."""
    merged = {entry.get("id"): entry for entry in local}
    merged.update({row.get("id"): row.get("payload", {}) for row in cloud_rows})
    return sorted(merged.values(), key=lambda entry: entry.get("id") or 0)


class HistoryRepository:
    def __init__(self, history_file: Path, cloud: SupabaseClient) -> None:
        self._file = Path(history_file)
        self._cloud = cloud

    @property
    def path(self) -> Path:
        return self._file

    # ------------------------------------------------------------------ local
    def read_local(self) -> List[Entry]:
        """Entries of the local file.

        Raises :class:`HistoryError` when the file cannot be read: returning an
        empty list would make the next write wipe the whole history.
        """
        if not self._file.exists():
            return []
        try:
            with self._file.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except ValueError:  # invalid JSON or invalid UTF-8
            self._quarantine_corrupt_file()
            return []
        except OSError as exc:
            raise HistoryError(f"Cannot read the history file {self._file}: {exc}") from exc
        if not isinstance(data, list):
            self._quarantine_corrupt_file()
            return []
        return data

    def write_local(self, data: List[Entry]) -> bool:
        tmp = self._file.with_name(self._file.name + ".tmp")
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            with FileLock(str(self._file) + ".lock"):
                with tmp.open("w", encoding="utf-8") as handle:
                    json.dump(data, handle, indent=4, ensure_ascii=False)
                os.replace(tmp, self._file)
            return True
        except OSError as exc:
            print(f"Error saving history file: {exc}")
            return False

    def _quarantine_corrupt_file(self) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = self._file.with_name(f"{self._file.name}.corrupt-{stamp}")
        try:
            os.replace(self._file, target)
            print(f"⚠️  History file was not valid JSON; moved it to {target}")
        except OSError as exc:
            print(f"⚠️  History file is not valid JSON and could not be moved aside: {exc}")

    def _backup_local(self) -> None:
        if self._file.exists():
            try:
                shutil.copy2(self._file, self._file.with_name(self._file.name + ".bak"))
            except OSError:
                pass  # a failed backup must never block the sync

    # ------------------------------------------------------------ cloud-aware
    def read_all(self) -> List[Entry]:
        """Cloud and local entries merged (cloud wins); local only when offline.

        Entries that have not reached the cloud yet are kept, so they can never
        be dropped by a delete or have their id handed out again.
        """
        return _merge_by_id(self.read_local(), self._cloud.select_all() or [])

    def write_all(self, data: List[Entry]) -> bool:
        """Write the local file. Cloud sync is separate (see :meth:`push`)."""
        return self.write_local(data)

    def push(self, entry: Entry, *, force: bool) -> bool:
        return self._cloud.upsert(entry.get("id"), entry, force=force)

    def delete_remote(self, entry_id: Any) -> bool:
        return self._cloud.delete(entry_id)

    def sync_with_cloud(self) -> bool:
        """Best-effort two-way merge between the local file and Supabase.

        Cloud entries win on id conflicts (the cloud is shared between devices);
        local-only entries are pushed up. Returns ``True`` when the cloud was
        reachable.
        """
        cloud_rows = self._cloud.select_all()
        if cloud_rows is None:
            return False

        local = self.read_local()
        cloud_ids = {row.get("id") for row in cloud_rows}

        self._backup_local()
        self.write_local(_merge_by_id(local, cloud_rows))

        for entry in local:
            if entry.get("id") not in cloud_ids:
                self._cloud.upsert(entry.get("id"), entry, force=True)
        return True

    # ---------------------------------------------------------------- lookups
    def next_id(self) -> int:
        entries = self.read_all()
        return max((entry.get("id") or 0 for entry in entries), default=0) + 1

    def find_by_video_id(self, video_id: Optional[str]) -> Optional[Entry]:
        """Locate a video (single or inside a playlist) by its extractor id.

        Reads the local file only: the session-start sync already mirrors the
        cloud, so the per-download duplicate check stays fast and offline-safe.
        """
        if not video_id:
            return None
        entries = self.read_local()
        for entry in entries:
            if entry.get("video_id") == video_id:
                return {
                    "id": entry.get("id"),
                    "location": entry.get("location"),
                    "status": entry.get("status"),
                    "is_playlist_video": False,
                }
        for entry in entries:
            for video in entry.get("videos", []):
                if video.get("video_id") == video_id:
                    return {
                        "id": entry.get("id"),
                        "playlist_title": entry.get("playlist_title"),
                        "location": video.get("location"),
                        "status": video.get("status"),
                        "is_playlist_video": True,
                    }
        return None

    # ----------------------------------------------------------------- export
    def export_to(self, destination: Path) -> int:
        """Write the full history (cloud-merged) to ``destination``; return the entry count."""
        entries = self.read_all()
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8") as handle:
            json.dump(entries, handle, indent=4, ensure_ascii=False)
        return len(entries)
