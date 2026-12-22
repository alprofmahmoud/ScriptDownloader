import json

import pytest

from scriptdownloader.cli.prompts import Prompter
from scriptdownloader.constants import Status
from scriptdownloader.downloads.models import DownloadChoices, DownloadPreferences
from scriptdownloader.errors import InputError
from scriptdownloader.features.channel import nfo
from scriptdownloader.features.channel import series_utils as su
from scriptdownloader.features.channel.downloader import ShowDownloader, ShowOptions
from scriptdownloader.features.channel.handlers import _show_options
from scriptdownloader.history.query_manager import QueryManager
from scriptdownloader.history.repository import HistoryRepository
from scriptdownloader.history.status_manager import PlaylistContext, ProgressUpdate, StatusManager
from scriptdownloader.history.supabase import SupabaseClient


# ------------------------------------------------------------------ pure helpers
def test_sanitize_name_and_channel_name_choice():
    assert su.sanitize_name('A:B/C*D? "E". ') == "ABCD E"
    assert su.sanitize_name("???", fallback="x") == "x"
    assert su.pick_channel_name({"channel": " Chan ", "uploader": "Up"}) == "Chan"
    assert su.pick_channel_name({"uploader": "Up"}) == "Up"
    assert su.pick_channel_name({}) is None and su.pick_channel_name(None) is None


def test_url_helpers():
    assert su.canonical_playlist_url("https://www.youtube.com/watch?v=x&list=PL1") == "https://www.youtube.com/playlist?list=PL1"
    assert su.canonical_playlist_url("https://vimeo.com/1") == "https://vimeo.com/1"
    assert su.channel_base_url("https://www.youtube.com/@name/videos?x=1") == "https://www.youtube.com/@name"
    assert su.channel_base_url("https://www.youtube.com/watch?v=x") is None
    assert su.channel_tab_url("https://youtube.com/@n", "playlists") == "https://www.youtube.com/@n/playlists"


def test_compress_indices():
    assert su.compress_indices([1, 2, 3, 5, 7, 8]) == "1-3,5,7-8"
    assert su.compress_indices([]) == ""


def test_season_store_is_stable_and_never_hands_out_season_zero(tmp_path):
    store = su.SeasonStore(tmp_path / "Show")
    assert (store.season_for("PL-a"), store.season_for("PL-b"), store.season_for("PL-a")) == (1, 2, 1)
    assert su.SeasonStore(tmp_path / "Show").season_for("PL-b") == 2  # reloaded from seasons.json
    (tmp_path / "Show" / "Season 07").mkdir()
    assert su.SeasonStore(tmp_path / "Show").season_for("PL-c") == 8  # looks at folders on disk too


def test_nfo_files_are_written_and_escaped(tmp_path):
    season = tmp_path / "Show" / "Season 01"
    season.mkdir(parents=True)
    (season / "001 - A [a].info.json").write_text(json.dumps(
        {"id": "a", "title": "Tom & <Jerry>", "playlist_index": 1, "upload_date": "20240102", "description": "l1\nl2"}))
    (season / "poster.jpg").write_bytes(b"x")

    result = nfo.write_season(season, 1, "My <Show>", season_title="Season One")

    assert result == {"episodes": 1, "image": "poster.jpg"}
    episode = (season / "001 - A [a].nfo").read_text()
    assert "Tom &amp; &lt;Jerry&gt;" in episode and "<aired>2024-01-02</aired>" in episode and "<episode>1</episode>" in episode
    assert "<title>Season One</title>" in (season / "season.nfo").read_text()
    assert "My &lt;Show&gt;" in (tmp_path / "Show" / "tvshow.nfo").read_text()
    assert (season / "landscape.jpg").exists()


def test_specials_are_numbered_by_upload_date(tmp_path):
    season = tmp_path / "Show" / "Season 00"
    season.mkdir(parents=True)
    for name, date in (("x", "20240301"), ("y", "20240101")):
        (season / f"{date} - {name} [{name}].info.json").write_text(
            json.dumps({"id": name, "title": name, "playlist_index": 9, "upload_date": date}))
    nfo.write_season(season, 0, "Show", episodes_by_date=True)
    assert "<episode>1</episode>" in (season / "20240101 - y [y].nfo").read_text()
    assert "<title>Specials</title>" in (season / "season.nfo").read_text()


# ------------------------------------------------------------- the downloader
class FakeCore:
    """Records jobs and records progress in the history the way ProgressRecorder would."""

    def __init__(self, status, finish=None, outcomes=None):
        self.status, self.jobs = status, []
        self.finish = finish  # video ids that "download"; None = all selected
        self.outcomes = list(outcomes or [])

    def run(self, job):
        self.jobs.append(job)
        season_dir = job.options["outtmpl"]["default"].rsplit("/", 1)[0].replace("%%", "%")
        ids = self.finish if self.finish is not None else job.entries_hint
        for number, video_id in enumerate(ids, 1):
            self.status.update_status_by_url_playlist(
                job.url, f"https://youtu.be/{video_id}",
                ProgressUpdate(status=Status.FINISHED, video_id=video_id, location=job.location),
                PlaylistContext(title="PL", index=number, count=len(ids), total_videos=job.playlist_total, extras=job.entry_extras),
            )
            with open(f"{season_dir}/{number:03d} - {video_id} [{video_id}].info.json", "w") as handle:
                json.dump({"id": video_id, "title": video_id, "playlist_index": number, "upload_date": "20240102"}, handle)
        return self.outcomes.pop(0) if self.outcomes else Status.FINISHED


class Resolver:
    def __init__(self, location):
        self.location = str(location)

    def resolve(self, preferences):
        return DownloadChoices(format_value="best", location=self.location)


def entries(*ids):
    return [{"id": i, "title": f"Title {i}"} for i in ids]


class Env:
    def __init__(self, tmp_path, catalog, prompter=None, finish=None, outcomes=None):
        cloud = SupabaseClient("", "", announce_missing=False)
        self.repo = HistoryRepository(tmp_path / "h.json", cloud)
        self.status = StatusManager(self.repo, throttle_seconds=0)
        self.queries = QueryManager(self.repo)
        self.location = tmp_path / "dl"
        self.location.mkdir(parents=True)
        self.core = FakeCore(self.status, finish, outcomes)
        self.reads = []

        def read(url):
            self.reads.append(url)
            return catalog.get(url)

        self.downloader = ShowDownloader(
            self.core, Resolver(self.location), self.queries, self.status,
            prompter or Prompter(interactive=False), read=read,
        )

    def history(self):
        return self.repo.read_local()


PL = "https://www.youtube.com/playlist?list=PL1"


def playlist_catalog(ids=("a", "b", "c"), **extra):
    return {PL: {"id": "PL1", "title": "First Playlist", "channel": "My Channel", "entries": entries(*ids), **extra}}


def patch_job_hint(env):
    """FakeCore needs to know which videos the job covers: derive them from playlist_items."""
    original = env.core.run

    def run(job):
        items = job.options["playlist_items"]
        chosen = []
        for part in items.split(","):
            low, _dash, high = part.partition("-")
            chosen += range(int(low), int(high or low) + 1)
        job.entries_hint = [env.catalog_ids[i - 1] for i in chosen]
        return original(job)

    env.core.run = run


def make_env(tmp_path, catalog, ids, **kwargs):
    env = Env(tmp_path, catalog, **kwargs)
    env.catalog_ids = list(ids)
    patch_job_hint(env)
    return env


def test_season_download_builds_the_layout_and_records_the_season(tmp_path):
    env = make_env(tmp_path, playlist_catalog(), "abc")

    ok = env.downloader.download_season(PL, DownloadPreferences(), ShowOptions(start=1, end=3))

    assert ok is True
    job = env.core.jobs[0]
    show_dir = env.location / "My Channel"
    assert job.options["playlist_items"] == "1-3"
    assert job.options["outtmpl"]["default"] == f"{show_dir}/Season 01/%(playlist_index)03d - %(title)s [%(id)s].%(ext)s"
    assert job.options["outtmpl"]["pl_thumbnail"] == f"{show_dir}/Season 01/poster.%(ext)s"
    assert job.is_playlist and job.playlist_total == 3
    entry = env.history()[0]
    assert (entry["show_name"], entry["season"], entry["status"]) == ("My Channel", 1, Status.FINISHED)
    assert entry["season_dir"] == str(show_dir / "Season 01")
    assert json.loads((show_dir / "seasons.json").read_text()) == {"PL1": 1}
    assert (show_dir / "tvshow.nfo").exists() and (show_dir / "Season 01" / "season.nfo").exists()
    assert (show_dir / "Season 01" / "001 - a [a].nfo").exists()


def test_percent_in_names_cannot_inject_template_fields(tmp_path):
    env = make_env(tmp_path, playlist_catalog(channel="100% Real"), "abc")
    env.downloader.download_season(PL, DownloadPreferences(), ShowOptions(start=1, end=1))
    assert "100%% Real" in env.core.jobs[0].options["outtmpl"]["default"]


def test_a_season_with_a_missing_video_is_an_error(tmp_path):
    env = make_env(tmp_path, playlist_catalog(), "abc", finish=["a", "c"])
    assert env.downloader.download_season(PL, DownloadPreferences(), ShowOptions(start=1, end=3)) is False
    assert env.history()[0]["status"] == Status.ERROR


def test_cancelled_season_is_reported_and_writes_no_nfo(tmp_path):
    env = make_env(tmp_path, playlist_catalog(), "abc", outcomes=[Status.CANCELLED])
    assert env.downloader.download_season(PL, DownloadPreferences(), ShowOptions(start=1, end=3)) is False
    assert not (env.location / "My Channel" / "tvshow.nfo").exists()


def seed_other_playlist(env):
    env.status.update_status_by_url_playlist(
        "https://other", "https://youtu.be/b", ProgressUpdate(status=Status.FINISHED, video_id="b"),
        PlaylistContext(title="Other", index=1),
    )


@pytest.mark.parametrize("mode, items", [("skip", "1,3"), ("download", "1-3"), ("ask", "1,3")])
def test_duplicates_modes(tmp_path, mode, items):
    # "ask" without a terminal falls back to the safe answer: skip.
    env = make_env(tmp_path, playlist_catalog(), "abc")
    seed_other_playlist(env)
    env.downloader.download_season(PL, DownloadPreferences(), ShowOptions(start=1, end=3, duplicates=mode))
    assert env.core.jobs[0].options["playlist_items"] == items


def test_asking_about_a_duplicate_uses_the_answer(tmp_path):
    answers = iter(["download"])
    prompter = Prompter(interactive=True, input_fn=lambda _prompt: next(answers))
    env = make_env(tmp_path, playlist_catalog(), "abc", prompter=prompter)
    seed_other_playlist(env)
    env.downloader.download_season(PL, DownloadPreferences(), ShowOptions(start=1, end=3))
    assert env.core.jobs[0].options["playlist_items"] == "1-3"


def test_season_needs_a_readable_playlist_and_a_valid_url(tmp_path):
    env = make_env(tmp_path, {}, "")
    with pytest.raises(InputError, match="Could not read"):
        env.downloader.download_season(PL, DownloadPreferences(), ShowOptions(start=1, end=1))
    with pytest.raises(InputError, match="Invalid URL"):
        env.downloader.download_season("not-a-url")


def test_unknown_channel_name_must_be_given_when_not_interactive(tmp_path):
    catalog = playlist_catalog()
    del catalog[PL]["channel"]
    env = make_env(tmp_path, catalog, "abc")
    with pytest.raises(InputError, match="required"):
        env.downloader.download_season(PL, DownloadPreferences(), ShowOptions(start=1, end=1))
    assert env.downloader.download_season(
        PL, DownloadPreferences(), ShowOptions(start=1, end=1, show_name="Named")) is True
    assert (env.location / "Named").is_dir()


# -------------------------------------------------------------------- channel
CHANNEL = "https://www.youtube.com/@chan"


def channel_catalog(unreadable=False):
    playlists = {
        "id": "UC1", "channel": "Chan", "channel_id": "UC1",
        "entries": [{"id": "PL1", "title": "One"}, {"id": "PL2", "title": "Two"}],
    }
    uploads = {"entries": entries("a", "b", "c", "x", "y")}
    catalog = {
        f"{CHANNEL}/playlists": playlists,
        f"{CHANNEL}/videos": uploads,
        "https://www.youtube.com/playlist?list=PL1": {"id": "PL1", "title": "One", "entries": entries("a", "b")},
        "https://www.youtube.com/playlist?list=PL2": {"id": "PL2", "title": "Two", "entries": entries("c")},
    }
    if unreadable:
        del catalog["https://www.youtube.com/playlist?list=PL2"]
    return catalog


def make_channel_env(tmp_path, **kwargs):
    env = Env(tmp_path, channel_catalog(kwargs.pop("unreadable", False)), **kwargs)
    env.catalog_ids = ["a", "b", "c", "x", "y"]
    # Each season's videos: map the playlist url to its own ids.
    lookup = {
        "https://www.youtube.com/playlist?list=PL1": ["a", "b"],
        "https://www.youtube.com/playlist?list=PL2": ["c"],
        f"{CHANNEL}/videos": ["a", "b", "c", "x", "y"],
    }
    original = env.core.run

    def run(job):
        ids = lookup[job.url]
        chosen = []
        for part in job.options["playlist_items"].split(","):
            low, _d, high = part.partition("-")
            chosen += range(int(low), int(high or low) + 1)
        job.entries_hint = [ids[i - 1] for i in chosen]
        return original(job)

    env.core.run = run
    return env


def test_channel_downloads_one_season_per_playlist_and_the_specials(tmp_path):
    env = make_channel_env(tmp_path)

    ok = env.downloader.download_channel(CHANNEL + "/featured", DownloadPreferences(), ShowOptions(specials=True))

    assert ok is True
    assert [j.options["outtmpl"]["default"].split("/")[-2] for j in env.core.jobs] == ["Season 01", "Season 02", "Season 00"]
    specials = env.core.jobs[2]
    assert specials.options["playlist_items"] == "4-5"  # only the uploads that are in no playlist
    assert "%(upload_date)s" in specials.options["outtmpl"]["default"]
    channel = next(e for e in env.history() if e.get("entry_type") == "channel")
    assert channel["status"] == Status.FINISHED and channel["finished_playlists"] == 3
    assert [r["season"] for r in channel["playlists"]] == [1, 2, 0]
    assert channel["channel_name"] == "Chan" and channel["channel_url"] == CHANNEL


def test_specials_are_left_out_unless_asked_for(tmp_path):
    env = make_channel_env(tmp_path)
    env.downloader.download_channel(CHANNEL, DownloadPreferences(), ShowOptions())  # not interactive: default no
    assert len(env.core.jobs) == 2
    env = make_channel_env(tmp_path / "second")
    env.downloader.download_channel(CHANNEL, DownloadPreferences(), ShowOptions(specials=False))
    assert len(env.core.jobs) == 2


def test_an_unreadable_playlist_skips_the_specials_check_and_marks_an_error(tmp_path):
    env = make_channel_env(tmp_path, unreadable=True)
    ok = env.downloader.download_channel(CHANNEL, DownloadPreferences(), ShowOptions(specials=True))
    assert ok is False and len(env.core.jobs) == 1
    assert f"{CHANNEL}/videos" not in env.reads
    channel = next(e for e in env.history() if e.get("entry_type") == "channel")
    assert channel["status"] == Status.ERROR


def test_cancelling_a_season_stops_the_channel(tmp_path):
    env = make_channel_env(tmp_path, outcomes=[Status.CANCELLED])
    assert env.downloader.download_channel(CHANNEL, DownloadPreferences(), ShowOptions()) is False
    assert len(env.core.jobs) == 1
    channel = next(e for e in env.history() if e.get("entry_type") == "channel")
    assert channel["status"] == Status.CANCELLED


def test_channel_rejects_non_channel_links(tmp_path):
    env = make_channel_env(tmp_path)
    with pytest.raises(InputError, match="not a channel link"):
        env.downloader.download_channel("https://www.youtube.com/watch?v=abc")


def test_declining_the_confirmation_downloads_nothing(tmp_path):
    prompter = Prompter(interactive=True, input_fn=lambda _prompt: "n")
    env = make_channel_env(tmp_path, prompter=prompter)
    assert env.downloader.download_channel(CHANNEL, DownloadPreferences(), ShowOptions(specials=False)) is False
    assert env.core.jobs == [] and not any(e.get("entry_type") == "channel" for e in env.history())


def test_specials_flags_conflict():
    from types import SimpleNamespace

    args = SimpleNamespace(show_name=None, duplicates=None, specials=True, no_specials=True)
    with pytest.raises(InputError):
        _show_options(args)
