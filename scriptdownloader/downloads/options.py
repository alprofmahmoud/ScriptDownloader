"""Builders for yt-dlp option dictionaries and output templates."""

from __future__ import annotations

import os
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

import yt_dlp

from ..utils.formats import FormatsManager
from .models import DownloadChoices

DEFAULT_FILENAME_TEMPLATE = "%(title,uploader)s _ %(id)s.%(ext)s"

# Title clean-up applied before the file name is built, in order.
# Each entry is (regex, replacement).
TITLE_CLEANUP_RULES = (
    (r"^(.{1,150}).*$", r"\1"),  # truncate to 150 characters
    (r"[\"']", ""),  # drop quotes
    (r"#\S*|\d+\.?\d*K|\b(views|reactions|subscribers|4k)\b", ""),  # hashtags, "12K", noise words
    (r"[|｜❙•·\-–—]", ""),  # separators
    (r"\s+", " "),  # collapse whitespace
    (r"^\s+|\s+$", ""),  # trim
)

BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def escape_template(text: str) -> str:
    """Make ``text`` literal inside a yt-dlp output template (``%`` is special)."""
    return text.replace("%", "%%")


def clean_title(title: str) -> str:
    """The title as yt-dlp will see it after :data:`TITLE_CLEANUP_RULES`."""
    for pattern, replacement in TITLE_CLEANUP_RULES:
        title = re.sub(pattern, replacement, title)
    return title


def upload_date_to_epoch(upload_date: Optional[str]) -> int:
    """Convert yt-dlp's ``YYYYMMDD`` to epoch seconds, or *now* if missing/invalid."""
    if upload_date:
        try:
            return int(datetime.strptime(upload_date, "%Y%m%d").timestamp())
        except ValueError:
            pass
    return int(time.time())


def resolve_outtmpl(
    video_info: Optional[Dict[str, Any]],
    location: str,
    relative_template: Optional[str] = None,
) -> str:
    """Build the yt-dlp ``outtmpl``.

    If a file with the default name already exists on disk (but the video is not
    in the history), the name is disambiguated with uploader + upload timestamp
    instead of overwriting it. ``relative_template`` (playlist/series layouts)
    replaces the default file template and skips that check.
    """
    base_dir = escape_template(location)

    if relative_template:
        return os.path.join(base_dir, relative_template)

    default_template = os.path.join(base_dir, DEFAULT_FILENAME_TEMPLATE)
    if not video_info:
        return default_template

    title = clean_title(video_info.get("title") or "NA")
    video_id = video_info.get("id") or "NA"
    ext = video_info.get("ext") or "mp4"
    if not os.path.exists(os.path.join(location, f"{title} _ {video_id}.{ext}")):
        return default_template

    uploader = video_info.get("uploader") or "NA"
    epoch = upload_date_to_epoch(video_info.get("upload_date"))
    print(
        "A file with the same name already exists locally (not tracked in "
        "history) — renaming with uploader + upload timestamp to avoid overwriting it."
    )
    return os.path.join(base_dir, f"%(title)s _ {escape_template(uploader)}_{epoch}.%(ext)s")


def _title_cleanup_postprocessor() -> Dict[str, Any]:
    replacer = yt_dlp.postprocessor.MetadataParserPP.replacer
    return {
        "key": "MetadataParser",
        "actions": [(replacer, "title", pattern, repl) for pattern, repl in TITLE_CLEANUP_RULES],
        "when": "pre_process",
    }


def user_agent_headers(user_agent: str) -> Dict[str, str]:
    return {"User-Agent": user_agent, **BROWSER_HEADERS}


def build_ydl_options(
    choices: DownloadChoices,
    *,
    video_info: Optional[Dict[str, Any]] = None,
    relative_template: Optional[str] = None,
    embed_thumbnail: bool = False,
    user_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble the yt-dlp options for a normal download."""
    selector, sort = FormatsManager.resolve(choices.format_value)
    postprocessors: List[Dict[str, Any]] = [_title_cleanup_postprocessor()]

    options: Dict[str, Any] = {
        "format": selector,
        "outtmpl": resolve_outtmpl(video_info, choices.location, relative_template),
        "merge_output_format": "mp4",
        "no_warnings": True,
        "ignoreerrors": True,
    }
    if sort:
        options["format_sort"] = sort
    if user_agent:
        options["http_headers"] = user_agent_headers(user_agent)
    if embed_thumbnail:
        options["writethumbnail"] = True
        postprocessors += [
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg"},
            {"key": "EmbedThumbnail"},
        ]
    options["postprocessors"] = postprocessors
    return options

