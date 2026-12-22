import json

from scriptdownloader.constants import Status
from scriptdownloader.history.query_manager import QueryManager
from scriptdownloader.history.repository import HistoryRepository
from scriptdownloader.history.status_manager import PlaylistContext, ProgressUpdate, StatusManager
from scriptdownloader.history.supabase import SupabaseClient

from conftest import FakeResponse


def make_repo(tmp_path, session=None, url="https://x.supabase.co", key="k"):
    cloud = SupabaseClient(url, key, session=session, notify=lambda _m: None, announce_missing=False)
    return HistoryRepository(tmp_path / "history.json", cloud)


# ---------------------------------------------------------------- repository
def test_write_is_atomic_and_readable(tmp_path):
    repo = make_repo(tmp_path, url="")
    assert repo.write_local([{"id": 1}])
    assert repo.read_local() == [{"id": 1}]
    assert not list(tmp_path.glob("*.tmp"))


def test_corrupt_file_is_moved_aside_not_overwritten(tmp_path, capsys):
    repo = make_repo(tmp_path, url="")
    (tmp_path / "history.json").write_text("{not json")
    assert repo.read_local() == []
    assert list(tmp_path.glob("history.json.corrupt-*"))
    assert "moved it to" in capsys.readouterr().out


def test_next_id_starts_at_one_and_increments(tmp_path):
    repo = make_repo(tmp_path, url="")
    assert repo.next_id() == 1
    repo.write_local([{"id": 4}, {"id": 2}])
    assert repo.next_id() == 5


def test_sync_merges_cloud_wins_and_pushes_local_only(tmp_path, fake_session):
    session = fake_session(get=FakeResponse(payload=[{"id": 1, "payload": {"id": 1, "status": "finished"}}]))
    repo = make_repo(tmp_path, session)
    repo.write_local([{"id": 1, "status": "error"}, {"id": 2, "status": "error"}])

    assert repo.sync_with_cloud() is True

    merged = {e["id"]: e for e in repo.read_local()}
    assert merged[1]["status"] == "finished"  # cloud wins
    assert 2 in merged  # local-only entry kept
    assert (tmp_path / "history.json.bak").exists()
    posts = [c for c in session.calls if c[0] == "post"]
    assert [c[2]["json"]["id"] for c in posts] == [2]  # only the local-only entry is pushed


def test_sync_reports_unreachable_cloud(tmp_path, fake_session):
    repo = make_repo(tmp_path, fake_session(get=OSError("down")))
    assert repo.sync_with_cloud() is False


def test_find_by_video_id_in_single_and_playlist(tmp_path):
    repo = make_repo(tmp_path, url="")
    repo.write_local([
        {"id": 1, "video_id": "aaa", "location": "/d", "status": "finished"},
        {"id": 2, "playlist_title": "P", "videos": [{"video_id": "bbb", "location": "/p", "status": "finished"}]},
    ])
    assert repo.find_by_video_id("aaa")["id"] == 1
    hit = repo.find_by_video_id("bbb")
    assert hit["is_playlist_video"] and hit["playlist_title"] == "P"
    assert repo.find_by_video_id("zzz") is None


def test_export_writes_all_entries(tmp_path):
    repo = make_repo(tmp_path, url="")
    repo.write_local([{"id": 1}, {"id": 2}])
    assert repo.export_to(tmp_path / "out" / "h.json") == 2
    assert json.loads((tmp_path / "out" / "h.json").read_text()) == [{"id": 1}, {"id": 2}]


# ------------------------------------------------------------- status manager
def test_status_manager_creates_then_updates_single(tmp_path):
    repo = make_repo(tmp_path, url="")
    status = StatusManager(repo, throttle_seconds=0)
    url = "https://example.com/v"
    status.update_status_by_url(url, ProgressUpdate(Status.DOWNLOADING, "/d", "10%", "137+140", "Title", "vid1"))
    status.update_status_by_url(url, ProgressUpdate(Status.FINISHED, percent="100%"))

    (entry,) = repo.read_local()
    assert entry["status"] == "finished" and entry["percent_str"] == "100%"
    assert entry["location"] == "/d" and entry["video_title"] == "Title"  # kept from the first update
    assert entry["format_id"] == "137+140" and entry["video_id"] == "vid1"


def test_error_update_does_not_erase_known_details(tmp_path):
    """Regression: the original script reset format/title/percent when a download failed."""
    repo = make_repo(tmp_path, url="")
    status = StatusManager(repo, throttle_seconds=0)
    url = "https://example.com/v"
    status.update_status_by_url(url, ProgressUpdate(Status.DOWNLOADING, "/d", "42%", "18", "T", "v"))
    status.update_status_by_url(url, ProgressUpdate(Status.ERROR, location="/d"))
    (entry,) = repo.read_local()
    assert entry["status"] == "error" and entry["format_id"] == "18" and entry["video_title"] == "T"


def test_playlist_status_and_progress(tmp_path):
    repo = make_repo(tmp_path, url="")
    status = StatusManager(repo, throttle_seconds=0)
    ctx = PlaylistContext("PL", 1, 2, 2)
    status.update_status_by_url_playlist("https://p", "https://v1", ProgressUpdate(Status.FINISHED, "/d", "100%"), ctx)
    status.update_status_by_url_playlist("https://p", "https://v2", ProgressUpdate(Status.DOWNLOADING, "/d", "5%"), PlaylistContext("PL", 2, 2, 2))
    (entry,) = repo.read_local()
    assert entry["status"] == "downloading" and len(entry["videos"]) == 2
    status.update_status_by_url_playlist("https://p", "https://v2", ProgressUpdate(Status.FINISHED, "/d", "100%"), PlaylistContext("PL", 2, 2, 2))
    assert repo.read_local()[0]["status"] == "finished"


def test_calculate_playlist_status_rules():
    calc = StatusManager.calculate_playlist_status
    assert calc([]) == Status.QUEUED
    assert calc([{"status": "finished"}]) == Status.FINISHED
    assert calc([{"status": "finished"}, {"status": "downloading"}]) == Status.DOWNLOADING
    assert calc([{"status": "finished"}, {"status": "error"}]) == Status.ERROR


def test_progress_pushes_are_throttled(tmp_path, fake_session):
    session = fake_session()
    repo = make_repo(tmp_path, session)
    status = StatusManager(repo, throttle_seconds=60)
    url = "https://example.com/v"
    for pct in ("1%", "2%", "3%"):
        status.update_status_by_url(url, ProgressUpdate(Status.DOWNLOADING, "/d", pct))
    posts_during = [c for c in session.calls if c[0] == "post"]
    status.update_status_by_url(url, ProgressUpdate(Status.FINISHED, percent="100%"))
    posts_after = [c for c in session.calls if c[0] == "post"]
    assert len(posts_during) == 1  # creation only; ticks inside the window are skipped
    assert len(posts_after) == 2  # the terminal update is always pushed


# -------------------------------------------------------------- query manager
def test_query_by_status_and_playlist_progress(tmp_path):
    repo = make_repo(tmp_path, url="")
    repo.write_local([
        {"id": 1, "url": "u1", "status": "error", "percent_str": "3%"},
        {"id": 2, "url": "u2", "status": "finished", "percent_str": "100%"},
        {"id": 3, "playlist_url": "p", "playlist_count": 4, "total_videos": 4, "status": "downloading",
         "videos": [{"status": "finished"}, {"status": "downloading"}]},
    ])
    queries = QueryManager(repo)
    incomplete = queries.query_by_status(Status.INCOMPLETE)
    assert [e["id"] for e in incomplete["entries"]] == [1, 3]
    assert incomplete["has_playlist"] is True
    assert incomplete["entries"][1]["downloaded_count"] == 1
    assert len(queries.query_by_status(None)["entries"]) == 3
    assert [e["id"] for e in queries.query_by_status([Status.FINISHED])["entries"]] == [2]


def test_query_by_url_variants(tmp_path):
    repo = make_repo(tmp_path, url="")
    repo.write_local([
        {"id": 1, "url": "u1", "location": "/a"},
        {"id": 2, "playlist_url": "p", "playlist_title": "PL", "total_videos": 2,
         "videos": [{"url": "v1", "status": "finished", "location": "/b", "playlist_index": 1}]},
    ])
    q = QueryManager(repo)
    assert q.query_by_url("u1") == {"id": 1, "location": "/a"}
    assert q.query_by_url("p")["is_playlist"] and q.query_by_url("p")["downloaded_count"] == 1
    assert q.query_by_url("v1")["playlist_index"] == 1
    assert q.query_by_url("nope") is None and q.query_by_url(None) is None


def test_delete_entry_removes_locally_and_in_cloud(tmp_path, fake_session):
    session = fake_session(get=FakeResponse(payload=[]))
    repo = make_repo(tmp_path, session)
    repo.write_local([{"id": 1}, {"id": 2}])
    q = QueryManager(repo)
    assert q.delete_entry(1) is True
    assert [e["id"] for e in repo.read_local()] == [2]
    assert any(c[0] == "delete" and c[1].endswith("?id=eq.1") for c in session.calls)
    assert q.delete_entry(99) is False


# ------------------------------------------------------------- supabase client
def test_supabase_not_configured_is_silent_and_safe():
    messages = []
    client = SupabaseClient("", "", notify=messages.append)
    assert client.select_all() is None
    assert client.upsert(1, {}) is False
    assert len(messages) == 1  # announced once, not per call


def test_supabase_backoff_skips_progress_pushes_after_failure(fake_session):
    session = fake_session(post=OSError("boom"))
    client = SupabaseClient("https://x", "k", session=session, notify=lambda _m: None)
    assert client.upsert(1, {}, force=True) is False
    calls = len(session.calls)
    assert client.upsert(1, {}, force=False) is False
    assert len(session.calls) == calls  # no new request while backing off
    client.upsert(1, {}, force=True)
    assert len(session.calls) == calls + 1  # forced pushes still try


def test_supabase_ping_messages(fake_session):
    def ping(code):
        return SupabaseClient("https://x", "k", session=fake_session(get=FakeResponse(code))).ping()

    assert ping(200)[0] is True
    assert "key rejected" in ping(401)[1]
    assert "SUPABASE_SETUP.md" in ping(404)[1]


# ------------------------------------------------------ show / season / channel
def test_playlist_extras_are_stored_and_survive_later_updates(tmp_path):
    repo = make_repo(tmp_path, url="")
    status = StatusManager(repo, throttle_seconds=0)
    extras = {"show_name": "My Show", "season": 2, "season_dir": "/d/My Show/Season 02", "channel_url": None}
    context = PlaylistContext(title="PL", index=1, count=2, total_videos=2, extras=extras)
    status.update_status_by_url_playlist("https://pl", "https://v1", ProgressUpdate(status=Status.DOWNLOADING), context)
    status.update_status_by_url_playlist("https://pl", "https://v1", ProgressUpdate(status=Status.FINISHED), context)

    entry = repo.read_local()[0]
    assert entry["show_name"] == "My Show" and entry["season"] == 2
    assert "channel_url" not in entry  # None extras are not written
    assert entry["status"] == Status.FINISHED


def test_entries_without_extras_keep_the_original_shape(tmp_path):
    repo = make_repo(tmp_path, url="")
    StatusManager(repo, throttle_seconds=0).update_status_by_url_playlist(
        "https://pl", "https://v1", ProgressUpdate(status=Status.FINISHED), PlaylistContext(title="PL", index=1)
    )
    assert set(repo.read_local()[0]) == {
        "id", "playlist_url", "playlist_title", "total_videos", "playlist_count",
        "percent_playlist", "status", "videos",
    }


def test_update_playlist_fields_merges_and_pushes(tmp_path, fake_session):
    session = fake_session()
    repo = make_repo(tmp_path, session)
    status = StatusManager(repo, throttle_seconds=0)
    status.update_status_by_url_playlist(
        "https://pl", "https://v1", ProgressUpdate(status=Status.FINISHED), PlaylistContext(title="PL", index=1)
    )
    session.calls.clear()

    updated = status.update_playlist_fields("https://pl", {"status": Status.ERROR, "season": 3})

    assert updated["status"] == Status.ERROR and repo.read_local()[0]["season"] == 3
    assert [c[0] for c in session.calls] == ["post"]
    assert status.update_playlist_fields("https://nope", {"status": "x"}) is None
    assert status.update_playlist_fields(None, {"status": "x"}) is None


def test_upsert_channel_entry_creates_once_then_updates(tmp_path):
    repo = make_repo(tmp_path, url="")
    status = StatusManager(repo, throttle_seconds=0)
    first = status.upsert_channel_entry("https://youtube.com/@a", {"channel_name": "A", "status": Status.DOWNLOADING})
    second = status.upsert_channel_entry("https://youtube.com/@a", {"status": Status.FINISHED})

    entries = repo.read_local()
    assert len(entries) == 1 and first["id"] == second["id"]
    assert entries[0]["entry_type"] == "channel" and entries[0]["status"] == Status.FINISHED
    assert entries[0]["channel_name"] == "A"
    assert status.upsert_channel_entry(None, {}) is None


def test_channel_entries_show_their_url_in_the_status_table(tmp_path):
    repo = make_repo(tmp_path, url="")
    StatusManager(repo, throttle_seconds=0).upsert_channel_entry(
        "https://youtube.com/@a", {"status": Status.ERROR, "playlists": []}
    )
    rows = QueryManager(repo).query_by_status([Status.ERROR])["entries"]
    assert rows[0]["url"] == "https://youtube.com/@a" and rows[0]["status"] == Status.ERROR


def test_finished_elsewhere_ignores_the_playlist_itself_and_unfinished_videos(tmp_path):
    repo = make_repo(tmp_path, url="")
    repo.write_local([
        {"id": 1, "url": "https://v/a", "video_id": "a", "status": "finished", "location": "/d"},
        {"id": 2, "url": "https://v/e", "video_id": "e", "status": "error", "location": "/d"},
        {"id": 3, "playlist_url": "https://pl1", "playlist_title": "One", "videos": [
            {"video_id": "b", "status": "finished", "location": "/d/one"},
            {"video_id": "c", "status": "error"},
        ]},
        {"id": 4, "playlist_url": "https://pl2", "playlist_title": "Two", "videos": [
            {"video_id": "b", "status": "finished", "location": "/d/two"},
            {"video_id": "d", "status": "finished", "location": "/d/two"},
        ]},
    ])
    queries = QueryManager(repo)

    found = queries.finished_elsewhere("https://pl2")

    # b and d are already finished inside pl2 itself, so re-running pl2 must not ask about them;
    # c and e never finished.
    assert set(found) == {"a"}
    assert found["a"]["is_playlist_video"] is False
    everywhere = queries.finished_elsewhere()
    assert set(everywhere) == {"a", "b", "d"} and everywhere["b"]["playlist_title"] == "One"
    assert set(queries.finished_elsewhere("https://pl1")) == {"a", "d"}
    assert queries.get_playlist_entry("https://pl1")["id"] == 3
    assert queries.get_playlist_entry("https://none") is None
