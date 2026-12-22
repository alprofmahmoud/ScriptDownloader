import os

import pytest

import scriptdownloader.downloads.core as core_module
from scriptdownloader.cli.prompts import Prompter
from scriptdownloader.constants import Status
from scriptdownloader.downloads.batch import BatchDownloader, PendingUrlQueue
from scriptdownloader.downloads.core import DownloadCore, ProgressRecorder, classify_failure
from scriptdownloader.downloads.models import DownloadChoices, DownloadJob, DownloadPreferences
from scriptdownloader.downloads.options import build_ydl_options, escape_template, resolve_outtmpl
from scriptdownloader.downloads.playlist import sanitize_for_filesystem
from scriptdownloader.downloads.ranges import resolve_range
from scriptdownloader.errors import InputError
from scriptdownloader.history.repository import HistoryRepository
from scriptdownloader.history.status_manager import StatusManager
from scriptdownloader.history.supabase import SupabaseClient


def make_status(tmp_path):
    cloud = SupabaseClient("", "", announce_missing=False)
    repo = HistoryRepository(tmp_path / "h.json", cloud)
    return repo, StatusManager(repo, throttle_seconds=0)


class FakeYDL:
    """Stands in for yt_dlp.YoutubeDL. ``script`` is called with (self, urls)."""

    script = staticmethod(lambda ydl, urls: None)
    instances = []

    def __init__(self, params=None):
        self.params = params or {}
        FakeYDL.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def download(self, urls):
        FakeYDL.script(self, urls)

    def process_ie_result(self, info, download=True):
        FakeYDL.script(self, [info.get("webpage_url")])

    def extract_info(self, url, download=False):
        return {"id": "vid", "title": "T", "ext": "mp4"}


@pytest.fixture(autouse=True)
def fake_ydl(monkeypatch):
    FakeYDL.instances = []
    FakeYDL.script = staticmethod(lambda ydl, urls: None)
    monkeypatch.setattr(core_module.yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


# ---------------------------------------------------------------------- options
def test_escape_template_protects_percent():
    assert escape_template("100% Pure") == "100%% Pure"


def test_outtmpl_default_and_escaping(tmp_path):
    loc = str(tmp_path / "50%")
    assert resolve_outtmpl(None, loc).startswith(loc.replace("%", "%%"))


def test_outtmpl_avoids_overwriting_untracked_file(tmp_path, capsys):
    (tmp_path / "T _ abc.mp4").write_text("x")
    info = {"title": "T", "id": "abc", "ext": "mp4", "uploader": "Up", "upload_date": "20240101"}
    template = resolve_outtmpl(info, str(tmp_path))
    assert "Up_" in template and "%(id)s" not in template
    assert "already exists" in capsys.readouterr().out


def test_build_options_presets_and_extras(tmp_path):
    choices = DownloadChoices("720p", str(tmp_path))
    options = build_ydl_options(choices, embed_thumbnail=True, user_agent="UA/1")
    assert options["format_sort"] == ["res:720", "proto"]
    assert options["http_headers"]["User-Agent"] == "UA/1"
    assert options["writethumbnail"] is True
    assert [p["key"] for p in options["postprocessors"]] == ["MetadataParser", "FFmpegThumbnailsConvertor", "EmbedThumbnail"]


def test_build_options_passes_raw_selector_through(tmp_path):
    options = build_ydl_options(DownloadChoices("137+140", str(tmp_path)))
    assert options["format"] == "137+140" and "format_sort" not in options


def test_playlist_template_is_really_applied(tmp_path):
    """Regression: the original .replace() on the template silently never matched,
    so playlists were never placed in a <playlist title> folder."""
    template = f"%(playlist_title)s{os.sep}%(title)s.%(ext)s"
    options = build_ydl_options(DownloadChoices("best", str(tmp_path)), relative_template=template)
    assert options["outtmpl"] == os.path.join(str(tmp_path), template)


# ------------------------------------------------------------------------- core
def test_classify_failure():
    assert classify_failure("ERROR: Private video") == Status.SKIPPED_PRIVATE
    assert classify_failure("Video unavailable") == Status.SKIPPED_UNAVAILABLE
    assert classify_failure("HTTP 500") == Status.ERROR


def test_run_records_finished_download(tmp_path, fake_ydl):
    repo, status = make_status(tmp_path)

    def script(ydl, urls):
        hook = ydl.params["progress_hooks"][0]
        info = {"id": "v1", "title": "T", "format_id": "18"}
        hook({"status": "downloading", "_percent_str": "\x1b[0;94m 50.0%\x1b[0m", "info_dict": info})
        hook({"status": "finished", "info_dict": info})

    fake_ydl.script = staticmethod(script)
    job = DownloadJob(url="https://e/v", options={}, location="/d")
    assert DownloadCore(status).run(job) == Status.FINISHED
    (entry,) = repo.read_local()
    assert entry["status"] == "finished" and entry["percent_str"] == "100%" and entry["video_id"] == "v1"


def test_run_maps_exceptions_to_statuses(tmp_path, fake_ydl):
    repo, status = make_status(tmp_path)
    core = DownloadCore(status)

    def raise_private(ydl, urls):
        raise core_module.yt_dlp.utils.DownloadError("ERROR: Private video")

    fake_ydl.script = staticmethod(raise_private)
    assert core.run(DownloadJob("https://e/1", {}, "/d")) == Status.SKIPPED_PRIVATE
    assert repo.read_local()[0]["status"] == "skipped_private"  # no longer overwritten by "error"

    def interrupt(ydl, urls):
        raise KeyboardInterrupt

    fake_ydl.script = staticmethod(interrupt)
    assert core.run(DownloadJob("https://e/2", {}, "/d")) == Status.CANCELLED


def test_silent_failure_without_finish_event_is_an_error(tmp_path, fake_ydl):
    repo, status = make_status(tmp_path)
    outcome = DownloadCore(status).run(DownloadJob("https://e/3", {}, "/d"))
    assert outcome == Status.ERROR and repo.read_local()[0]["status"] == "error"


def test_untracked_job_never_touches_history(tmp_path, fake_ydl):
    repo, status = make_status(tmp_path)

    def boom(ydl, urls):
        raise core_module.yt_dlp.utils.DownloadError("nope")

    fake_ydl.script = staticmethod(boom)
    DownloadCore(status).run(DownloadJob("https://e/4", {"listformats": True}, track_history=False))
    assert repo.read_local() == []  # listing formats used to leave phantom "error" entries


def test_stale_preloaded_info_falls_back_to_fresh_download(tmp_path, fake_ydl):
    _, status = make_status(tmp_path)
    calls = []

    def script(ydl, urls):
        calls.append(urls)
        hook = ydl.params["progress_hooks"][0]
        hook({"status": "finished", "info_dict": {"id": "v"}})

    class Stale(FakeYDL):
        def process_ie_result(self, info, download=True):
            raise RuntimeError("expired")

    fake_ydl.script = staticmethod(script)
    core_module.yt_dlp.YoutubeDL = Stale
    job = DownloadJob("https://e/5", {}, "/d", preloaded_info={"webpage_url": "x"})
    assert DownloadCore(status).run(job) == Status.FINISHED
    assert calls == [["https://e/5"]]


def test_probe_returns_none_on_failure(tmp_path, monkeypatch):
    _, status = make_status(tmp_path)

    class Broken(FakeYDL):
        def extract_info(self, url, download=False):
            raise RuntimeError("blocked; please report this issue on github")

    monkeypatch.setattr(core_module.yt_dlp, "YoutubeDL", Broken)
    assert DownloadCore(status).probe_video_info("https://e/x") is None


def test_progress_recorder_routes_playlist_events(tmp_path):
    repo, status = make_status(tmp_path)
    job = DownloadJob("https://pl", {}, "/d", is_playlist=True, playlist_total=3)
    recorder = ProgressRecorder(status, job)
    recorder.on_progress({"status": "finished", "info_dict": {
        "id": "a", "title": "A", "playlist_index": 1, "playlist_title": "PL", "webpage_url": "https://v/a"}})
    (entry,) = repo.read_local()
    assert entry["playlist_url"] == "https://pl" and entry["total_videos"] == 3
    assert entry["videos"][0]["status"] == "finished"


# --------------------------------------------------------------------- playlist
def test_range_prompts_use_total_as_default_end():
    assert resolve_range(Prompter(interactive=False), None, None, 12) == (1, 12)


def test_range_validation():
    prompter = Prompter(interactive=False)
    with pytest.raises(InputError):
        resolve_range(prompter, 5, 2, 10)
    with pytest.raises(InputError):
        resolve_range(prompter, 0, 2, 10)


def test_sanitize_for_filesystem():
    assert sanitize_for_filesystem('A:B/C*D?"E"') == "ABCDE"


# ------------------------------------------------------------------------ batch
def test_pending_queue_consumes_urls_in_order(tmp_path):
    path = tmp_path / "q.txt"
    path.write_text("https://a\n\nhttps://b\n")
    queue = PendingUrlQueue(path)
    assert queue.peek() == "https://a"
    assert queue.pop() == ("https://a", 2)
    assert queue.pop() == ("https://b", 1)
    assert queue.pop() == (None, 0)
    assert path.read_text() == ""


def test_pending_queue_missing_file(tmp_path, capsys):
    assert PendingUrlQueue(tmp_path / "none.txt").peek() is None
    assert "Not found" in capsys.readouterr().out


class StubResolver:
    def __init__(self, tmp_path):
        self.calls = 0
        self.tmp_path = tmp_path

    def resolve(self, prefs):
        self.calls += 1
        return DownloadChoices("best", str(self.tmp_path))


class StubCore:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.urls = []

    def run(self, job):
        self.urls.append(job.url)
        return self.outcomes.pop(0)


class StubQueries:
    def query_by_url(self, url):
        return None

    def next_id(self):
        return 1


class StubDisplay:
    def show_not_found(self, *a, **k):
        pass


def run_batch(tmp_path, content, outcomes, **kwargs):
    queue = tmp_path / "q.txt"
    queue.write_text(content)
    resolver, core = StubResolver(tmp_path), StubCore(outcomes)
    batch = BatchDownloader(core, resolver, StubQueries(), StubDisplay())
    return batch.run(queue, DownloadPreferences(), **kwargs), resolver, core, queue


def test_batch_resolves_choices_once_by_default(tmp_path):
    ok, resolver, core, _ = run_batch(tmp_path, "https://a\nhttps://b\n", [Status.FINISHED] * 2)
    assert ok and resolver.calls == 1 and core.urls == ["https://a", "https://b"]


def test_batch_ask_each_resolves_every_time(tmp_path):
    _, resolver, _, _ = run_batch(tmp_path, "https://a\nhttps://b\n", [Status.FINISHED] * 2, ask_each=True)
    assert resolver.calls == 2


def test_batch_skips_invalid_and_stops_on_cancel(tmp_path):
    ok, _, core, queue = run_batch(tmp_path, "nonsense\nhttps://a\nhttps://b\n", [Status.CANCELLED])
    assert ok is False and core.urls == ["https://a"]
    assert queue.read_text().strip() == "https://b"  # the rest of the queue survives a Ctrl+C


def test_batch_empty_queue(tmp_path, capsys):
    ok, resolver, _, _ = run_batch(tmp_path, "", [])
    assert ok is False and resolver.calls == 0  # no prompts when there is nothing to do


def test_rerun_hint_names_the_right_command():
    from scriptdownloader.downloads.single import rerun_hint

    assert "sdv channel https://c" in rerun_hint({"entry_type": "channel", "channel_url": "https://c"})
    assert "sdv season https://p" in rerun_hint({"playlist_url": "https://p", "season": 2})
    assert "sdv playlist https://p" in rerun_hint({"playlist_url": "https://p"})
