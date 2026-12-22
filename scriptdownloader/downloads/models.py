"""Plain data carried between the CLI, the choice resolver and the downloader."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class DownloadPreferences:
    """What the user asked for. ``None`` means "ask me" (or use the default)."""

    quality: Optional[str] = None  # a preset key ("720p") or a raw yt-dlp selector
    output: Optional[str] = None  # destination folder
    embed_thumbnail: bool = False
    user_agent: Optional[str] = None
    force: bool = False  # download even if the video is already in history


@dataclass(frozen=True)
class DownloadChoices:
    """Preferences after every missing value was resolved."""

    format_value: str
    location: str


@dataclass
class DownloadJob:
    """One yt-dlp invocation."""

    url: str
    options: Dict[str, Any]
    location: Optional[str] = None
    preloaded_info: Optional[Dict[str, Any]] = None
    is_playlist: bool = False
    playlist_total: Optional[int] = None
    #: Extra details stored on the playlist's history entry (show name, season, ...).
    entry_extras: Dict[str, Any] = field(default_factory=dict)
    #: ``False`` for read-only jobs (e.g. listing formats) that must not touch the history.
    track_history: bool = True
