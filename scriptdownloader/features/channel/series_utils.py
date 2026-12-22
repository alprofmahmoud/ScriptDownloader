"""Pure helpers (no network, no prompts) for the "Show/Season NN" layout:

- file-system safe names
- YouTube URL normalisation (playlist / channel / channel tabs)
- picking the channel name out of a yt-dlp info dict
- SeasonStore: stable "playlist id -> season number" mapping per show
- compress_indices: turns [1, 2, 3, 5] into "1-3,5" for yt-dlp's playlist_items
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union
from urllib.parse import parse_qs, urlparse

from ...utils.filenames import strip_invalid_chars

_CHANNEL_PATH = re.compile(r'^/(@[^/]+|channel/[^/]+|c/[^/]+|user/[^/]+)')
_SEASON_FOLDER = re.compile(r'Season (\d+)')

# Keys yt-dlp may use for the channel / uploader name, best first.
_CHANNEL_NAME_KEYS = ('channel', 'uploader', 'playlist_channel', 'playlist_uploader')


# ---------------------------------------------------------------- names ----
def sanitize_name(name: Optional[str], fallback: str = '') -> str:
    """Make a string safe to use as a folder/file name on any filesystem."""
    if not name:
        return fallback
    cleaned = strip_invalid_chars(str(name))
    cleaned = re.sub(r'\s+', ' ', cleaned).strip(' .')
    return cleaned or fallback


def pick_channel_name(info: Optional[Dict[str, Any]]) -> Optional[str]:
    """Return the channel name from a yt-dlp info dict, or None."""
    if not info:
        return None
    for key in _CHANNEL_NAME_KEYS:
        value = info.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


# ----------------------------------------------------------------- URLs ----
def _is_youtube_host(host: Optional[str]) -> bool:
    host = (host or '').lower()
    return host == 'youtu.be' or host == 'youtube.com' or host.endswith('.youtube.com')


def extract_playlist_id(url: str) -> Optional[str]:
    """The 'list=' id of a YouTube URL, or None."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if not _is_youtube_host(parsed.hostname):
        return None
    values = parse_qs(parsed.query).get('list')
    return values[0] if values else None


def canonical_playlist_url(url: str) -> str:
    """watch?v=..&list=PL.. -> https://www.youtube.com/playlist?list=PL..

    Keeps one history entry per playlist no matter how the link was copied.
    Non-YouTube URLs (or links without 'list=') are returned unchanged.
    """
    playlist_id = extract_playlist_id(url)
    if playlist_id:
        return f"https://www.youtube.com/playlist?list={playlist_id}"
    return url


def is_channel_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return (_is_youtube_host(parsed.hostname)
            and parsed.hostname != 'youtu.be'
            and bool(_CHANNEL_PATH.match(parsed.path)))


def channel_base_url(url: str) -> Optional[str]:
    """.../@name/videos?x=1 -> https://www.youtube.com/@name (None if not a channel)."""
    if not is_channel_url(url):
        return None
    match = _CHANNEL_PATH.match(urlparse(url).path)
    if match is None:
        return None
    return f"https://www.youtube.com{match.group(0)}"


def channel_tab_url(url: str, tab: str) -> Optional[str]:
    """Url of one tab of the channel, e.g. tab='playlists' or 'videos'."""
    base = channel_base_url(url)
    return f"{base}/{tab}" if base else None


# --------------------------------------------------------------- seasons ----
class SeasonStore:
    """Keeps the 'playlist id -> season number' mapping of one show.

    The mapping lives in <show folder>/seasons.json, so a playlist always
    keeps its season number, even if it is renamed. A playlist that has no
    number yet gets (highest existing season + 1), looking at both the
    mapping and the 'Season NN' folders already on disk. Season 00 is never
    handed out: it is reserved for specials.
    """

    FILENAME = 'seasons.json'

    def __init__(self, show_dir: Union[str, Path]) -> None:
        self.show_dir = Path(show_dir)
        self.path = self.show_dir / self.FILENAME
        self.seasons = self._load()

    # -- loading --
    def _load(self) -> Dict[str, int]:
        data = {}
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding='utf-8'))
                data = {str(k): int(v) for k, v in raw.items()}
            except (ValueError, TypeError, AttributeError, OSError):
                data = {}
        return data or self._scan_folders()

    def _season_folders(self) -> List[Tuple[int, Path]]:
        if not self.show_dir.is_dir():
            return []
        found = []
        for folder in sorted(self.show_dir.glob('Season *')):
            match = _SEASON_FOLDER.fullmatch(folder.name)
            if match and folder.is_dir():
                found.append((int(match.group(1)), folder))
        return found

    def _scan_folders(self) -> Dict[str, int]:
        """Rebuild the mapping from the playlist-level info.json files that
        yt-dlp wrote inside each existing 'Season NN' folder."""
        seasons = {}
        for number, folder in self._season_folders():
            for info_file in folder.glob('*.info.json'):
                try:
                    info = json.loads(info_file.read_text(encoding='utf-8'))
                except (ValueError, OSError):
                    continue
                if info.get('_type') == 'playlist' and info.get('id'):
                    seasons[str(info['id'])] = number
        return seasons

    # -- numbering --
    def highest_season(self) -> int:
        highest = max(self.seasons.values(), default=0)
        for number, _folder in self._season_folders():
            highest = max(highest, number)
        return highest

    def season_for(self, playlist_id: object) -> int:
        """Season number of a playlist; assigns and saves a new one if needed."""
        key = str(playlist_id)
        if key not in self.seasons:
            self.seasons[key] = self.highest_season() + 1
            self.save()
        return self.seasons[key]

    def save(self) -> None:
        self.show_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + '.tmp')
        tmp.write_text(json.dumps(self.seasons, indent=2, ensure_ascii=False),
                       encoding='utf-8')
        os.replace(tmp, self.path)


# ------------------------------------------------------- playlist items ----
def compress_indices(indices: Iterable[int]) -> str:
    """[1, 2, 3, 5, 7, 8] -> '1-3,5,7-8' (yt-dlp's playlist_items syntax)."""
    numbers = sorted(set(indices))
    if not numbers:
        return ''
    parts = []
    start = prev = numbers[0]
    for n in numbers[1:]:
        if n == prev + 1:
            prev = n
            continue
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        start = prev = n
    parts.append(str(start) if start == prev else f"{start}-{prev}")
    return ','.join(parts)
