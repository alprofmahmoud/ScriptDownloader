"""Thin Supabase REST client for the ``download_history`` table.

Every row is ``{id, payload}`` where ``payload`` is the exact JSON object the
local history file stores for that download. The client never raises: network
problems are reported through ``notify`` and signalled by return values, so the
tool keeps working offline.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests


class SupabaseClient:
    TABLE = "download_history"
    #: After a failed push, skip non-essential pushes for this long.
    FAILURE_BACKOFF_SECONDS = 30.0
    #: Supabase returns at most this many rows per request by default.
    PAGE_SIZE = 1000

    def __init__(
        self,
        url: str,
        key: str,
        timeout: float = 4.0,
        *,
        session: Any = requests,
        notify: Callable[[str], None] = print,
        announce_missing: bool = True,
    ) -> None:
        self._url = (url or "").rstrip("/")
        self._key = key or ""
        self._timeout = timeout
        self._session = session
        self._notify = notify
        self._announce_missing = announce_missing
        self._announced = False
        self._suspended_until = 0.0

    # ------------------------------------------------------------------ state
    @property
    def enabled(self) -> bool:
        return bool(self._url and self._key)

    def _ready(self) -> bool:
        if self.enabled:
            return True
        if self._announce_missing and not self._announced:
            self._announced = True
            self._notify(
                "SUPABASE_URL / SUPABASE_KEY not configured — using the local "
                "history only (no cloud sync). Run `sdv doctor` for details."
            )
        return False

    # ---------------------------------------------------------------- helpers
    def _headers(self, prefer: str = "") -> Dict[str, str]:
        headers = {
            "apikey": self._key,
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _endpoint(self, query: str = "") -> str:
        return f"{self._url}/rest/v1/{self.TABLE}{query}"

    # -------------------------------------------------------------- operations
    def select_all(self) -> Optional[List[Dict[str, Any]]]:
        """Return every row, or ``None`` if the cloud could not be reached.

        ``None`` (unreachable) is deliberately different from ``[]`` (empty table).
        """
        if not self._ready():
            return None
        rows: List[Dict[str, Any]] = []
        try:
            while True:
                page = self._select_page(offset=len(rows))
                rows.extend(page)
                if len(page) < self.PAGE_SIZE:
                    return rows
        except Exception as exc:  # noqa: BLE001 - any failure means "offline"
            self._notify(f"Could not read history from Supabase ({exc}) — using the local copy.")
            return None

    def _select_page(self, offset: int) -> List[Dict[str, Any]]:
        query = f"?select=id,payload&order=id.asc&limit={self.PAGE_SIZE}&offset={offset}"
        response = self._session.get(self._endpoint(query), headers=self._headers(), timeout=self._timeout)
        response.raise_for_status()
        return response.json()

    def upsert(self, entry_id: Any, payload: Dict[str, Any], *, force: bool = True) -> bool:
        """Insert or update one row.

        Pushes with ``force=False`` (progress ticks) are skipped while the
        client is backing off after a failure; ``force=True`` always tries.
        """
        if not self._ready():
            return False
        if not force and time.monotonic() < self._suspended_until:
            return False
        try:
            response = self._session.post(
                self._endpoint("?on_conflict=id"),
                headers=self._headers(prefer="resolution=merge-duplicates"),
                json={"id": entry_id, "payload": payload},
                timeout=self._timeout,
            )
            response.raise_for_status()
            return True
        except Exception as exc:  # noqa: BLE001
            self._suspended_until = time.monotonic() + self.FAILURE_BACKOFF_SECONDS
            self._notify(
                f"Could not push update to Supabase ({exc}) — saved locally, "
                "will sync automatically on next run."
            )
            return False

    def delete(self, entry_id: Any) -> bool:
        if not self._ready():
            return False
        try:
            response = self._session.delete(
                self._endpoint(f"?id=eq.{entry_id}"),
                headers=self._headers(),
                timeout=self._timeout,
            )
            response.raise_for_status()
            return True
        except Exception as exc:  # noqa: BLE001
            self._notify(f"Deleted locally, but could not delete from Supabase ({exc}).")
            return False

    def ping(self) -> Tuple[bool, str]:
        """Check credentials and table access. Used by ``sdv doctor``."""
        if not self.enabled:
            return False, "SUPABASE_URL / SUPABASE_KEY are not set"
        try:
            response = self._session.get(
                self._endpoint("?select=id&limit=1"),
                headers=self._headers(),
                timeout=max(self._timeout, 8.0),
            )
        except Exception as exc:  # noqa: BLE001
            return False, f"cannot reach Supabase: {exc}"
        status = response.status_code
        if status == 200:
            return True, "connected, table download_history is readable"
        if status in (401, 403):
            return False, f"key rejected (HTTP {status}) — use the anon public key"
        if status == 404:
            return False, "table download_history not found — run the SQL in SUPABASE_SETUP.md"
        return False, f"unexpected response (HTTP {status})"
