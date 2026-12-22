"""Reading channel and playlist contents from YouTube (metadata only, nothing is downloaded)."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

import yt_dlp

Info = Dict[str, Any]
#: ``url -> info dict`` (or ``None`` when it could not be read). Injected so tests need no network.
FlatReader = Callable[[str], Optional[Info]]

UNAVAILABLE_TITLES = ("[Private video]", "[Deleted video]")


def flat_extract(url: str) -> Optional[Info]:
    """Metadata-only extraction (no per-video requests). ``None`` on failure."""
    options = {"extract_flat": True, "quiet": True, "no_warnings": True, "ignoreerrors": True}
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            return ydl.extract_info(url, download=False)
    except Exception as exc:  # noqa: BLE001
        reason = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        print(f"Could not read {url}: {reason}")
        return None


def usable_entries(info: Optional[Info]) -> List[Info]:
    """The entries of a flat info dict that have an id."""
    if not info:
        return []
    return [entry for entry in (info.get("entries") or []) if entry and entry.get("id")]


def is_unavailable(entry: Info) -> bool:
    """Private / deleted placeholders that can never be downloaded."""
    if (entry.get("title") or "") in UNAVAILABLE_TITLES:
        return True
    return entry.get("availability") in ("private", "needs_auth")
