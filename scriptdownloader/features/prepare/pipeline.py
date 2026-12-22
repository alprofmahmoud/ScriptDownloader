"""Orchestration: playlist -> one folder per video with chunk files and meta.json."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Tuple

from ...cli.prompts import Prompter
from .chunking import make_segments
from .client import Info, SubtitleChoice, YouTubeClient, select_subtitles
from .errors import PrepareError
from .naming import clean_text
from .output import META_FILE, VideoMeta, write_chunks, write_meta
from .settings import PrepareConfig
from .subtitles import parse_vtt


class Client(Protocol):
    """What the pipeline needs from YouTube; tests pass a fake."""

    def list_entries(self, url: str) -> Tuple[str, List[Optional[Info]]]: ...

    def video_info(self, url: str) -> Info: ...

    def download_subtitles(self, url: str, video_id: str, choice: SubtitleChoice) -> str: ...


class Outcome(Enum):
    PREPARED = "prepared"
    SKIPPED = "skipped"


@dataclass
class Summary:
    prepared: List[int] = field(default_factory=list)
    skipped: List[int] = field(default_factory=list)
    failed: List[int] = field(default_factory=list)


def run(config: PrepareConfig, prompter: Prompter, client: Optional[Client] = None) -> Summary:
    """Process every selected video. ``client`` can be replaced in tests."""
    client = client or YouTubeClient(config.network)
    playlist_title, entries = client.list_entries(config.url)
    playlist = config.naming.slug(playlist_title)
    root = config.root / config.naming.layout_path(config.course_id, playlist)
    print(f"playlist: {playlist} | {len(entries)} videos")

    summary = Summary()
    for number, entry in enumerate(entries, 1):  # numbering follows the playlist position
        if config.only and number not in config.only:
            continue
        try:
            if entry is None:
                raise PrepareError("video could not be fetched (private, deleted, or blocked)")
            outcome = _prepare_video(config, prompter, client, root, playlist, number, entry)
        except PrepareError as error:
            print(f"[{number}] FAILED: {error}")
            summary.failed.append(number)
            continue
        (summary.prepared if outcome is Outcome.PREPARED else summary.skipped).append(number)
    return summary


def _video_folder(config: PrepareConfig, root: Path, playlist: str, number: int, title: str) -> Path:
    return root / config.naming.video_stem(config.course_id, number, title, playlist)


def _is_done(config: PrepareConfig, folder: Path) -> bool:
    """A folder with meta.json is protected: it may hold a manual split."""
    return not config.force and (folder / META_FILE).exists()


def _skip(number: int, title: str, reason: str) -> Outcome:
    print(f"[{number}] {title}: {reason}. Skipped.")
    return Outcome.SKIPPED


def _video_url(info: Info) -> str:
    return info.get("webpage_url") or info.get("url") or f"https://www.youtube.com/watch?v={info['id']}"


def _accept_auto_captions(config: PrepareConfig, prompter: Prompter, number: int, title: str) -> bool:
    if config.auto_ok:
        print(f"[{number}] {title}: auto-generated subtitles (--auto)")
        return True
    # Non-interactive runs answer "no": auto captions are lower quality, so opt in with --auto.
    return prompter.confirm(f"\n[{number}] {title}\nOnly auto-generated subtitles exist. Continue?", default=False)


def _prepare_video(
    config: PrepareConfig,
    prompter: Prompter,
    client: Client,
    root: Path,
    playlist: str,
    number: int,
    entry: Dict[str, Any],
) -> Outcome:
    # Cheap check first: re-runs must not cost extra YouTube requests.
    hint = entry.get("title")
    if hint and _is_done(config, _video_folder(config, root, playlist, number, hint)):
        return _skip(number, hint, "already prepared (use --force to redo)")

    has_details = "subtitles" in entry or "automatic_captions" in entry
    info = entry if has_details else client.video_info(_video_url(entry))
    title = clean_text(info.get("title") or f"video{number}")
    folder = _video_folder(config, root, playlist, number, title)
    if _is_done(config, folder):
        return _skip(number, title, "already prepared (use --force to redo)")

    choice = select_subtitles(info, config.lang)
    if choice is None:
        return _skip(number, title, "no subtitles available")
    if choice.kind == "auto" and not _accept_auto_captions(config, prompter, number, title):
        return _skip(number, title, "auto-generated subtitles declined")

    url = _video_url(info)
    lines = parse_vtt(client.download_subtitles(url, info["id"], choice))
    if not lines:
        raise PrepareError(f"{title}: subtitles are empty")

    segments, mode = make_segments(info.get("chapters"), info.get("duration"), lines[-1].start, config.split)
    chunks = write_chunks(folder, title, segments, lines, config.block_seconds, config.naming)
    if not chunks:
        raise PrepareError(f"{title}: no subtitle text fell inside the computed ranges")

    write_meta(folder, VideoMeta(
        course_id=config.course_id, playlist=playlist, video_no=number, title=title,
        url=url, subtitle_type=choice.kind, split=mode, chunks=chunks,
    ))
    print(f"[{number}] {title}: {choice.kind}, {len(chunks)} chunks ({mode}) -> {folder}")
    return Outcome.PREPARED
