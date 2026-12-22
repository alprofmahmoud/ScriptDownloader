"""Downloads into a Jellyfin "Show/Season NN" layout and writes the NFO metadata files.

::

    <download folder>/<Channel name>/tvshow.nfo
    <download folder>/<Channel name>/seasons.json
    <download folder>/<Channel name>/Season 01/001 - Title [id].mkv|mp4
    <download folder>/<Channel name>/Season 01/season.nfo, poster.jpg, ...

* :meth:`ShowDownloader.download_season`   one playlist  -> one season of its channel
* :meth:`ShowDownloader.download_channel`  every playlist of a channel -> one season each

Everything goes through :class:`~scriptdownloader.downloads.core.DownloadCore`, so each
playlist is tracked in the normal history (and Supabase) like any other playlist, and the
channel itself gets one summary entry.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ...prompts import Prompter
from ...constants import Status
from ...downloads.choices import ChoiceResolver
from ...downloads.core import DownloadCore
from ...downloads.models import DownloadJob, DownloadPreferences
from ...downloads.options import build_ydl_options, escape_template
from ...downloads.ranges import resolve_range
from ...errors import InputError
from ...history.query_manager import QueryManager
from ...history.status_manager import StatusManager
from ...utils.validators import resolve_url
from . import nfo
from . import series_utils as su
from .catalog import FlatReader, Info, flat_extract, is_unavailable, usable_entries
from .modes import DUPLICATES_ASK, DUPLICATES_DOWNLOAD, DUPLICATES_SKIP

SPECIALS_SEASON = 0
SPECIALS_TITLE = "Specials"


@dataclass(frozen=True)
class ShowOptions:
    """What the command line says about a show download. ``None`` means "ask me"."""

    show_name: Optional[str] = None
    duplicates: str = DUPLICATES_ASK
    start: Optional[int] = None  # season only
    end: Optional[int] = None  # season only
    specials: Optional[bool] = None  # channel only: also fetch videos that are in no playlist


@dataclass(frozen=True)
class Show:
    name: str
    directory: Path
    channel_url: Optional[str]


@dataclass
class SeasonPlan:
    """One playlist (or the "no playlist" uploads) that becomes one season."""

    season: int
    playlist_url: str
    title: str
    entries: List[Info]
    start: int
    end: int
    specials: bool = False
    allowed_ids: Optional[Set[str]] = None
    total_videos: Optional[int] = None


@dataclass
class PlaylistSnapshot:
    """One playlist of the channel as it was read."""

    id: str
    title: str
    url: str
    entries: List[Info]
    readable: bool
    season: int = 0


@dataclass(frozen=True)
class Specials:
    """Uploads that are in no playlist."""

    url: str
    entries: List[Info]
    ids: Set[str]


@dataclass
class SeasonRow:
    """One line of the channel's history entry; field names are the stored keys."""

    playlist_id: Optional[str]
    playlist_url: str
    title: str
    season: int
    total_videos: int
    status: str


@dataclass(frozen=True)
class SeasonResult:
    status: str  # Status.FINISHED | Status.ERROR | Status.CANCELLED
    finished: int
    expected: int


class ShowDownloader:
    def __init__(
        self,
        core: DownloadCore,
        resolver: ChoiceResolver,
        queries: QueryManager,
        status: StatusManager,
        prompter: Prompter,
        read: FlatReader = flat_extract,
    ) -> None:
        self._core = core
        self._resolver = resolver
        self._queries = queries
        self._status = status
        self._prompter = prompter
        self._read = read

    # ------------------------------------------------------------------ helpers
    def _resolve_show(
        self,
        info: Optional[Info],
        base_dir: str,
        override: Optional[str],
        channel_url: Optional[str] = None,
    ) -> Show:
        """Show name from ``--show-name``, else the channel name yt-dlp reports, else ask."""
        name = override or su.pick_channel_name(info)
        if not name:
            name = self._prompter.ask("Channel name could not be detected. Show name")
        folder = su.sanitize_name(name)
        if not folder:
            raise InputError("The show name has no usable characters for a folder name.")
        channel_url = channel_url or (info or {}).get("channel_url") or (info or {}).get("uploader_url")
        return Show(name=name, directory=Path(base_dir) / folder, channel_url=channel_url)

    @staticmethod
    def _season_options(base: Dict[str, Any], season_dir: Path, items: str, specials: bool) -> Dict[str, Any]:
        """The regular options plus the Jellyfin-specific ones."""
        if specials:
            # No playlist_index: it shifts whenever the channel uploads something new.
            name = "%(upload_date)s - %(title)s [%(id)s].%(ext)s"
        else:
            name = "%(playlist_index)03d - %(title)s [%(id)s].%(ext)s"
        directory = escape_template(str(season_dir))
        options = dict(base)
        options["outtmpl"] = {
            "default": os.path.join(directory, name),
            # The playlist thumbnail becomes the season image.
            "pl_thumbnail": os.path.join(directory, "poster.%(ext)s"),
        }
        options["writeinfojson"] = True
        options["writethumbnail"] = True
        options["postprocessors"] = list(base.get("postprocessors", [])) + [
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"}
        ]
        options["playlist_items"] = items
        options["windowsfilenames"] = True
        options["sleep_interval"] = 1
        options["max_sleep_interval"] = 3
        return options

    def _confirm_duplicates(
        self, selected: List[Tuple[int, Info]], playlist_url: str, mode: str
    ) -> Set[str]:
        """Ids of the selected videos to skip because they are already finished elsewhere."""
        if mode == DUPLICATES_DOWNLOAD:
            return set()
        already = self._queries.finished_elsewhere(playlist_url)
        skip: Set[str] = set()
        for _index, entry in selected:
            hit = already.get(entry["id"])
            if not hit or is_unavailable(entry):
                continue
            if mode == DUPLICATES_SKIP or self._ask_skip(entry, hit):
                skip.add(entry["id"])
        return skip

    def _ask_skip(self, entry: Info, hit: Dict[str, Any]) -> bool:
        title = entry.get("title") or "Unknown title"
        if len(title) > 50:
            title = title[:47] + "..."
        where = hit.get("playlist_title") or hit.get("location")
        if where:
            print(f"Already downloaded — stored in: {where}")
        answer = self._prompter.ask_choice(
            f"Already downloaded: {title}",
            {"skip": "Do not download it again", "download": "Download it again"},
            default="skip",
        )
        return answer == "skip"

    # --------------------------------------------------------- one playlist = one season
    def _download_season(
        self, base_options: Dict[str, Any], location: str, show: Show, plan: SeasonPlan, duplicates: str
    ) -> SeasonResult:
        """Download the chosen videos of one playlist into ``Season NN``."""
        season_dir = show.directory / f"Season {plan.season:02d}"
        season_dir.mkdir(parents=True, exist_ok=True)

        selected = [
            (index, entry)
            for index, entry in enumerate(plan.entries, 1)
            if plan.start <= index <= plan.end
            and (plan.allowed_ids is None or entry["id"] in plan.allowed_ids)
        ]
        skip_ids = self._confirm_duplicates(selected, plan.playlist_url, duplicates)
        chosen = [(index, entry) for index, entry in selected if entry["id"] not in skip_ids]
        expected_ids = [entry["id"] for _i, entry in chosen if not is_unavailable(entry)]
        if not chosen:
            print(f"Season {plan.season:02d}: nothing to download.")
            return SeasonResult(Status.FINISHED, 0, 0)

        options = self._season_options(
            base_options, season_dir, su.compress_indices(index for index, _e in chosen), plan.specials
        )
        job = DownloadJob(
            url=plan.playlist_url,
            options=options,
            location=location,
            is_playlist=True,
            playlist_total=plan.total_videos if plan.total_videos is not None else len(plan.entries),
            entry_extras={
                "channel_name": show.name,
                "show_name": show.name,
                "channel_url": show.channel_url,
                "season": plan.season,
                "season_dir": str(season_dir),
            },
        )
        if self._core.run(job) == Status.CANCELLED:
            return SeasonResult(Status.CANCELLED, 0, len(expected_ids))

        try:
            nfo.write_season(
                season_dir, plan.season, show.name,
                season_title=plan.title, episodes_by_date=plan.specials,
            )
        except Exception as exc:  # noqa: BLE001 - metadata is a bonus; the videos are already saved
            print(f"⚠️ Could not write the NFO files: {exc}")

        entry = self._queries.get_playlist_entry(plan.playlist_url) or {}
        finished_ids = {v.get("video_id") for v in entry.get("videos", []) if v.get("status") == Status.FINISHED}
        missing = [video_id for video_id in expected_ids if video_id not in finished_ids]
        status = Status.ERROR if missing else Status.FINISHED
        self._status.update_playlist_fields(
            plan.playlist_url,
            {"status": status, "season": plan.season, "playlist_title": plan.title},
        )
        done = len(expected_ids) - len(missing)
        suffix = f" — {len(missing)} failed or unavailable" if missing else ""
        print(f"Season {plan.season:02d}: {done}/{len(expected_ids)} video(s) downloaded{suffix}")
        return SeasonResult(status, done, len(expected_ids))

    # ------------------------------------------------------ option 1: a single playlist
    def download_season(
        self,
        url: Optional[str] = None,
        preferences: DownloadPreferences = DownloadPreferences(),
        options: ShowOptions = ShowOptions(),
    ) -> bool:
        url = resolve_url(url, self._prompter)
        if url is None:
            return False

        playlist_url = su.canonical_playlist_url(url)
        info = self._read(playlist_url)
        entries = usable_entries(info)
        if info is None or not entries:
            raise InputError("Could not read any videos from this URL. Is it a playlist link?")

        playlist_title = info.get("title") or info.get("id") or "Playlist"
        playlist_id = info.get("id") or su.extract_playlist_id(playlist_url) or playlist_title

        start, end = resolve_range(self._prompter, options.start, options.end, len(entries))
        choices = self._resolver.resolve(preferences)
        base_options = build_ydl_options(choices, user_agent=preferences.user_agent)
        show = self._resolve_show(info, choices.location, options.show_name)
        print(f"Channel: {show.name}\nPlaylist: {playlist_title} — {len(entries)} videos")

        season = su.SeasonStore(show.directory).season_for(playlist_id)
        print(f"-> {show.directory.name}/Season {season:02d}")
        plan = SeasonPlan(season, playlist_url, playlist_title, entries, start, end)
        result = self._download_season(base_options, choices.location, show, plan, options.duplicates)
        return result.status == Status.FINISHED

    # ------------------------------------------------------- option 2: a whole channel
    def download_channel(
        self,
        url: Optional[str] = None,
        preferences: DownloadPreferences = DownloadPreferences(),
        options: ShowOptions = ShowOptions(),
    ) -> bool:
        url = resolve_url(url, self._prompter)
        if url is None:
            return False
        channel_url = su.channel_base_url(url)
        if not channel_url:
            raise InputError(
                "This is not a channel link. Use a link like youtube.com/@name, /channel/ID, /c/name or /user/name."
            )

        info = self._read(f"{channel_url}/playlists")
        if not info:
            raise InputError("Could not read the channel's playlists tab.")
        channel_id = info.get("channel_id") or info.get("uploader_id")
        playlists = [(entry["id"], entry.get("title") or entry["id"]) for entry in usable_entries(info)]
        print(f"Channel — {len(playlists)} playlist(s)")

        # Read every playlist once: needed for counts, duplicates, and to know which
        # uploads belong to no playlist.
        data = []
        for number, (playlist_id, title) in enumerate(playlists, 1):
            print(f"Reading playlist {number}/{len(playlists)}: {title}")
            playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}"
            playlist_info = self._read(playlist_url)
            data.append(PlaylistSnapshot(
                id=playlist_id, title=title, url=playlist_url,
                entries=usable_entries(playlist_info), readable=playlist_info is not None,
            ))

        if all(item.readable for item in data):
            specials = self._find_specials(url, data, options.specials)
        else:
            # An unreadable playlist would make its own videos look like "in no playlist"
            # and send them to Season 00 by mistake.
            print("⚠️ Some playlists could not be read — skipping the check "
                  "for videos that are in no playlist (Season 00).")
            specials = None

        choices = self._resolver.resolve(preferences)
        base_options = build_ydl_options(choices, user_agent=preferences.user_agent)
        show = self._resolve_show(info, choices.location, options.show_name, channel_url=channel_url)

        store = su.SeasonStore(show.directory)
        for item in data:
            item.season = store.season_for(item.id)

        print(f"\n{show.directory.name}/")
        for item in data:
            print(f"  Season {item.season:02d}: {item.title} ({len(item.entries)} videos)")
        if specials:
            print(f"  Season {SPECIALS_SEASON:02d}: {SPECIALS_TITLE} ({len(specials.ids)} videos)")
        if not self._prompter.confirm("Start the channel download?", default=True):
            print("Cancelled.")
            return False

        return self._run_channel(base_options, choices.location, show, channel_id, data, specials, options.duplicates)

    def _find_specials(
        self, url: str, data: List[PlaylistSnapshot], wanted: Optional[bool]
    ) -> Optional[Specials]:
        """Uploads that are in no playlist, when the user wants them. ``None`` otherwise."""
        uploads_url = su.channel_tab_url(url, "videos")
        assert uploads_url is not None  # the caller already checked this is a channel link
        uploads = self._read(uploads_url)
        if uploads is None:
            print("⚠️ Could not read the Videos tab — skipping the check for videos that are in no playlist.")
            return None
        upload_entries = usable_entries(uploads)
        in_playlists = {entry["id"] for item in data for entry in item.entries}
        ids = {entry["id"] for entry in upload_entries if entry["id"] not in in_playlists}
        if not ids:
            return None
        if wanted is None:
            wanted = self._prompter.confirm(
                f"{len(ids)} video(s) are in no playlist. Download them into Season {SPECIALS_SEASON:02d}?",
                default=False,
            )
        if not wanted:
            return None
        return Specials(url=uploads_url, entries=upload_entries, ids=ids)

    def _run_channel(
        self,
        base_options: Dict[str, Any],
        location: str,
        show: Show,
        channel_id: Optional[str],
        data: List[PlaylistSnapshot],
        specials: Optional[Specials],
        duplicates: str,
    ) -> bool:
        rows = [
            SeasonRow(
                playlist_id=item.id,
                playlist_url=item.url,
                title=item.title,
                season=item.season,
                total_videos=len(item.entries),
                status=Status.QUEUED if item.readable else Status.ERROR,
            )
            for item in data
        ]
        jobs = [
            (row, SeasonPlan(
                season=item.season, playlist_url=item.url, title=item.title,
                entries=item.entries, start=1, end=max(len(item.entries), 1),
            ))
            for item, row in zip(data, rows)
            if item.readable
        ]
        if specials:
            row = SeasonRow(None, specials.url, SPECIALS_TITLE, SPECIALS_SEASON, len(specials.ids), Status.QUEUED)
            rows.append(row)
            jobs.append((row, SeasonPlan(
                season=SPECIALS_SEASON, playlist_url=specials.url, title=SPECIALS_TITLE,
                entries=specials.entries, start=1, end=max(len(specials.entries), 1),
                specials=True, allowed_ids=specials.ids, total_videos=len(specials.ids),
            )))

        def save(status: str) -> None:
            self._status.upsert_channel_entry(show.channel_url, {
                "channel_name": show.name,
                "show_name": show.name,
                "channel_id": channel_id,
                "status": status,
                "total_playlists": len(rows),
                "finished_playlists": sum(1 for row in rows if row.status == Status.FINISHED),
                "playlists": [asdict(row) for row in rows],
            })

        save(Status.DOWNLOADING)
        try:
            for row, plan in jobs:
                print(f"\n=== Season {plan.season:02d}: {plan.title} ===")
                row.status = Status.DOWNLOADING
                save(Status.DOWNLOADING)
                try:
                    row.status = self._download_season(base_options, location, show, plan, duplicates).status
                except Exception as exc:  # noqa: BLE001 - one broken season must not stop the others
                    print(f"❌ Season {plan.season:02d} failed: {exc}")
                    row.status = Status.ERROR
                save(Status.DOWNLOADING)
                if row.status == Status.CANCELLED:
                    break
        except KeyboardInterrupt:
            print("\n⏹️ Channel download cancelled by user!")
            for row in rows:
                if row.status == Status.DOWNLOADING:
                    row.status = Status.CANCELLED

        final = self._overall_status([row.status for row in rows])
        save(final)
        finished = sum(1 for row in rows if row.status == Status.FINISHED)
        print(f"\nChannel '{show.name}': {final} ({finished}/{len(rows)} seasons finished)")
        return final == Status.FINISHED

    @staticmethod
    def _overall_status(statuses: List[str]) -> str:
        if Status.CANCELLED in statuses:
            return Status.CANCELLED
        if all(status == Status.FINISHED for status in statuses):
            return Status.FINISHED
        return Status.ERROR
