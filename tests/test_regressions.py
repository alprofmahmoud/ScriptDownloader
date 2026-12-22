"""One test per defect found in review; each failed before its fix."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yt_dlp
from conftest import FakeResponse

from scriptdownloader.prompts import Prompter
from scriptdownloader.downloads.options import resolve_outtmpl
from scriptdownloader.downloads.subtitles import SubtitleDownloader
from scriptdownloader.errors import ScriptDownloaderError
from scriptdownloader.history.query_manager import QueryManager
from scriptdownloader.history.repository import HistoryRepository
from scriptdownloader.history.supabase import SupabaseClient
from scriptdownloader.ui.menus.menu import Menu


def _cloud_with(rows):
    return SupabaseClient("u", "k", session=_Session(rows), notify=lambda _m: None)


class _Session:
    """A cloud table that honours ``limit``/``offset``; writes are accepted and ignored."""

    def __init__(self, rows):
        self.rows = rows

    def get(self, url, **_kwargs):
        query = dict(part.split("=", 1) for part in url.split("?", 1)[1].split("&"))
        start = int(query.get("offset", 0))
        size = min(int(query.get("limit", 1000)), 1000)  # Supabase caps a page at 1000
        return FakeResponse(payload=self.rows[start:start + size])

    def post(self, url, **_kwargs):
        return FakeResponse()

    def delete(self, url, **_kwargs):
        return FakeResponse()


def _row(entry_id):
    return {"id": entry_id, "payload": {"id": entry_id}}


def _repo(tmp_path, local, cloud_rows):
    path = tmp_path / "history.json"
    path.write_text(json.dumps(local), encoding="utf-8")
    return HistoryRepository(path, _cloud_with(cloud_rows))


@pytest.mark.parametrize("auto, expected_key", [(True, "writeautomaticsub"), (False, "writesubtitles")])
def test_subtitle_download_uses_real_yt_dlp_option_names(monkeypatch, tmp_path, auto, expected_key):
    seen = {}

    class FakeYDL:
        def __init__(self, options):
            seen.update(options)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=False):
            return {"automatic_captions" if auto else "subtitles": {"en": []}}

        def download(self, urls):
            return 0

    class Locations:
        def choose(self, _requested):
            return str(tmp_path)

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    downloader = SubtitleDownloader(Locations(), Prompter(interactive=False))
    assert downloader.download("https://x.test/v", lang="en")
    assert seen[expected_key] is True


def test_deleting_an_entry_keeps_entries_that_never_reached_the_cloud(tmp_path):
    repo = _repo(tmp_path, [{"id": 1}, {"id": 2}], [_row(1)])
    assert QueryManager(repo).delete_entry(1)
    assert [entry["id"] for entry in repo.read_local()] == [2]


def test_next_id_does_not_reuse_the_id_of_an_unsynced_entry(tmp_path):
    repo = _repo(tmp_path, [{"id": 1}, {"id": 2}], [_row(1)])
    assert repo.next_id() == 3


def test_select_all_reads_past_the_first_page():
    client = _cloud_with([_row(number) for number in range(1, 2501)])
    assert len(client.select_all()) == 2500


def test_history_that_cannot_be_read_is_never_treated_as_empty(tmp_path):
    repo = _repo(tmp_path, [], [])
    repo.path.unlink()
    repo.path.mkdir()  # reading now raises OSError
    with pytest.raises(ScriptDownloaderError):
        repo.read_local()


@pytest.mark.parametrize("content", [b'{"not": "a list"}', b"\xff\xfe garbage"])
def test_unusable_history_is_moved_aside(tmp_path, content):
    repo = _repo(tmp_path, [], [])
    repo.path.write_bytes(content)
    assert repo.read_local() == []
    assert list(tmp_path.glob("history.json.corrupt-*"))


def test_existing_file_is_detected_after_title_cleanup(tmp_path):
    (tmp_path / "My Video Part 1 _ abc.mp4").write_text("old", encoding="utf-8")
    info = {"title": "My Video - Part 1 #shorts", "id": "abc", "ext": "mp4", "uploader": "me"}
    assert "me_" in Path(resolve_outtmpl(info, str(tmp_path))).name


def test_end_of_input_leaves_the_menu_cleanly(monkeypatch):
    def closed(_prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert Menu("t", {"1": "a"}, {"1": lambda: None}).run() == "exit"


@pytest.mark.parametrize("flag", ["--block-seconds", "--chunk-min", "--max-chunk-min"])
def test_prepare_rejects_zero_instead_of_silently_using_the_default(tmp_path, flag):
    from scriptdownloader.cli.parser import build_parser
    from scriptdownloader.errors import InputError
    from scriptdownloader.features.prepare import handlers
    from scriptdownloader.features.prepare.naming import NamingRules

    class Locations:
        def choose(self, _requested):
            return str(tmp_path)

    class FakeApp:
        prompter = Prompter(interactive=False)
        locations = Locations()

    args = build_parser().parse_args(["prepare", "--course-id", "L1-x", flag, "0"])
    with pytest.raises(InputError):
        handlers._config(FakeApp(), args, "https://x.test/p", NamingRules())
