"""Writes the Jellyfin metadata files for one season folder that yt-dlp has just filled:

    <show folder>/tvshow.nfo      show name = channel name (created once)
    <season folder>/season.nfo    season name = playlist title
    <season folder>/<video>.nfo   one per episode (title, plot, aired, ...)
    <season folder>/landscape.*   copy of poster.* for the 16:9 "Thumb" type

It reads the *.info.json files that yt-dlp wrote next to each video.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from xml.sax.saxutils import escape

IMAGE_EXTS = ("jpg", "jpeg", "png", "webp")
INFO_SUFFIX = ".info.json"


def _write(path: Path, xml: str) -> None:
    path.write_text(xml, encoding="utf-8")


def _read_info(path: Path) -> Optional[Dict[str, Any]]:
    """Parse one info.json; None if it is unreadable/partial."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return data if isinstance(data, dict) else None


def keep_line_breaks(text: str) -> str:
    # Jellyfin merges single newlines into one line.
    # Two trailing spaces force a line break (invisible, text is unchanged).
    lines = text.replace("\r\n", "\n").split("\n")
    out = []
    for i, line in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        out.append(line.rstrip() + "  " if line.strip() and nxt.strip() else line)
    return "\n".join(out)


def make_episode_nfo(info_path: Path, info: Dict[str, Any], season: int, episode: int) -> None:
    date = info.get("upload_date") or ""  # format: YYYYMMDD
    aired = f"{date[:4]}-{date[4:6]}-{date[6:]}" if len(date) == 8 else ""
    plot = keep_line_breaks(info.get("description") or "")

    xml = f"""<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<episodedetails>
  <title>{escape(info.get("title") or "")}</title>
  <plot>{escape(plot)}</plot>
  <season>{season}</season>
  <episode>{episode}</episode>
  <aired>{aired}</aired>
</episodedetails>
"""
    # Same base name as the video, so Jellyfin links them together
    name = info_path.name
    base = name[:-len(INFO_SUFFIX)] if name.endswith(INFO_SUFFIX) else name
    _write(info_path.with_name(base + ".nfo"), xml)


def prepare_season_images(folder: Path) -> Optional[str]:
    # The playlist thumbnail is saved by the downloader as poster.<ext>.
    # Jellyfin reads poster.* as the season image; landscape.* is used by the
    # "Thumb" image type (16:9 cards).
    for ext in IMAGE_EXTS:
        poster = folder / f"poster.{ext}"
        if poster.exists():
            landscape = folder / f"landscape.{ext}"
            if not landscape.exists():
                shutil.copyfile(poster, landscape)
            return poster.name
    return None


def write_season(
    folder: Union[str, Path],
    season: int,
    show: str,
    season_title: Optional[str] = None,
    episodes_by_date: bool = False,
) -> Dict[str, Any]:
    """Write all NFO files for one season folder.

    season_title      Name shown for the season. Falls back to the playlist
                      title found in the info.json files.
    episodes_by_date  Number episodes 1..n by upload date instead of using
                      playlist_index. Used for Season 00 (videos that are in
                      no playlist), because their playlist_index shifts every
                      time the channel uploads something new.

    Returns {'episodes': n, 'image': name-or-None}.
    """
    folder = Path(folder).resolve()
    episodes: List[Tuple[Path, Dict[str, Any]]] = []
    fallback_title = ""
    for path in sorted(folder.glob("*" + INFO_SUFFIX)):
        info = _read_info(path)
        if info is None:
            print(f"Skipping unreadable metadata file: {path.name}")
            continue
        if info.get("_type") == "playlist":
            # Playlist-level file: only used as a fallback for the season title
            fallback_title = fallback_title or info.get("title") or ""
            continue
        fallback_title = info.get("playlist_title") or fallback_title
        episodes.append((path, info))

    if episodes_by_date:
        episodes.sort(key=lambda item: (item[1].get("upload_date") or "",
                                        item[1].get("id") or ""))
        numbers = list(range(1, len(episodes) + 1))
    else:
        numbers = [info.get("playlist_index") or 0 for _p, info in episodes]

    for (path, info), number in zip(episodes, numbers):
        make_episode_nfo(path, info, season, number)

    # Season name shown in Jellyfin = playlist title
    title = season_title or fallback_title or ("Specials" if season == 0 else "")
    if title:
        _write(folder / "season.nfo", f"""<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<season>
  <title>{escape(title)}</title>
  <seasonnumber>{season}</seasonnumber>
</season>
""")

    # Show name shown in Jellyfin = channel name (created once, in the parent folder)
    show_nfo = folder.parent / "tvshow.nfo"
    if not show_nfo.exists():
        _write(show_nfo, f"""<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<tvshow>
  <title>{escape(show)}</title>
</tvshow>
""")

    image = prepare_season_images(folder)
    print(f"Season {season} '{title}': {len(episodes)} episode NFO(s), "
          f"image: {image or 'none'}")
    return {"episodes": len(episodes), "image": image}
