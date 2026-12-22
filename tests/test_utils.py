import pytest

from scriptdownloader.cli.prompts import Prompter, choices_completer, path_completer
from scriptdownloader.errors import InputError, UserCancelled
from scriptdownloader.ui.colors import strip_ansi, visible_length
from scriptdownloader.ui.display import DisplayQuery, truncate_tail, truncate_url
from scriptdownloader.utils.formats import FormatsManager, quality_descriptions
from scriptdownloader.utils.locations import LocationsManager, resolve_location, shorten_path_for_display
from scriptdownloader.utils.validators import is_valid_url_format, prompt_for_url, resolve_url


def scripted(*answers):
    """An interactive prompter that answers from a list."""
    queue = list(answers)

    def fake_input(_prompt):
        if not queue:
            raise EOFError
        return queue.pop(0)

    return Prompter(interactive=True, input_fn=fake_input)


# ------------------------------------------------------------------- validators
def test_url_validation():
    assert is_valid_url_format("https://a.b/c") and is_valid_url_format("http://a")
    assert not is_valid_url_format("ftp://a") and not is_valid_url_format("") and not is_valid_url_format(None)


def test_resolve_url_given_invalid_raises(quiet_prompter):
    with pytest.raises(InputError):
        resolve_url("example.com", quiet_prompter)


def test_resolve_url_non_interactive_requires_url(quiet_prompter):
    with pytest.raises(InputError):
        resolve_url(None, quiet_prompter)


def test_prompt_for_url_retries_then_accepts():
    assert prompt_for_url(scripted("", "nope", "https://ok")) == "https://ok"


def test_prompt_for_url_quit_and_exhaustion():
    assert prompt_for_url(scripted("q")) is None
    assert prompt_for_url(scripted("a", "b", "c")) is None


# ---------------------------------------------------------------------- prompter
def test_ask_default_and_cancel():
    assert scripted("").ask("Label", "dflt") == "dflt"
    with pytest.raises(UserCancelled):
        scripted().ask("Label")


def test_ask_non_interactive():
    prompter = Prompter(interactive=False)
    assert prompter.ask("x", "d") == "d"
    with pytest.raises(InputError):
        prompter.ask("x")


def test_ask_choice_accepts_unique_prefix_and_default(capsys):
    choices = {"best": "B", "720p": "M", "audio": "A"}
    assert scripted("au").ask_choice("Q", choices, default="720p") == "audio"
    assert scripted("").ask_choice("Q", choices, default="720p") == "720p"
    assert Prompter(interactive=False).ask_choice("Q", choices, default="best") == "best"


def test_ask_int_validates():
    assert scripted("x", "0", "7").ask_int("N", minimum=1) == 7
    with pytest.raises(InputError):
        Prompter(interactive=False).ask_int("N", default=0, minimum=1)


def test_confirm():
    assert scripted("y").confirm("ok?") is True
    assert scripted("").confirm("ok?") is False
    assert Prompter(interactive=False).confirm("ok?") is False


def test_completers(tmp_path):
    assert choices_completer(["best", "480p", "audio"])("a") == ["audio"]
    (tmp_path / "Videos").mkdir()
    (tmp_path / "file.txt").write_text("")
    matches = path_completer(["/saved/x"])(str(tmp_path / "V"))
    assert matches == [str(tmp_path / "Videos") + "/"]
    assert path_completer(["/saved/x"])("/sa") == ["/saved/x"]


# ---------------------------------------------------------------------- formats
def test_format_resolution():
    selector, sort = FormatsManager.resolve("720p")
    assert selector == "bv*+ba/b" and sort == ["res:720", "proto"]
    assert FormatsManager.resolve("137+140") == ("137+140", None)
    assert FormatsManager.resolve("audio")[0] == "ba/b"


def test_format_choose_uses_request_default_and_custom():
    assert FormatsManager(Prompter(interactive=False)).choose("best") == "best"
    assert FormatsManager(Prompter(interactive=False)).choose(None) == "720p"
    assert FormatsManager(scripted("custom", "22")).choose(None) == "22"
    assert set(quality_descriptions()) == {"best", "720p", "480p", "audio"}


# -------------------------------------------------------------------- locations
def test_resolve_location(tmp_path, monkeypatch):
    root = tmp_path / "Downloads"
    assert resolve_location("Videos", root) == str(root / "Videos")
    assert resolve_location("/abs/x", root) == "/abs/x"
    monkeypatch.setenv("HOME", str(tmp_path))
    assert resolve_location("~/Movies", root) == str(tmp_path / "Movies")  # '~' used to be taken literally


def test_shorten_path(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert shorten_path_for_display(str(tmp_path / "a" / "b")) == "a/b"
    assert shorten_path_for_display(str(tmp_path)) == "~"
    assert shorten_path_for_display("/etc") == "/etc" and shorten_path_for_display(None) is None


def make_locations(tmp_path, prompter=None, max_saved=3):
    return LocationsManager(tmp_path / "loc.txt", tmp_path / "Downloads", prompter or Prompter(interactive=False), max_saved)


def test_choose_explicit_creates_and_remembers(tmp_path):
    locations = make_locations(tmp_path)
    chosen = locations.choose(str(tmp_path / "Movies"))
    assert (tmp_path / "Movies").is_dir() and locations.saved == [chosen]


def test_choose_default_non_interactive(tmp_path):
    assert make_locations(tmp_path).choose(None) == str(tmp_path / "Downloads")
    assert (tmp_path / "Downloads").is_dir()


def test_choose_interactive_new_path(tmp_path):
    locations = make_locations(tmp_path, scripted("Series"))
    assert locations.choose(None) == str(tmp_path / "Downloads" / "Series")


def test_saved_locations_evict_oldest(tmp_path):
    locations = make_locations(tmp_path, max_saved=2)
    for name in ("a", "b", "c"):
        locations.remember(str(tmp_path / name))
    assert [p.rsplit("/", 1)[1] for p in locations.saved] == ["b", "c"]


# -------------------------------------------------------------------------- ui
def test_ansi_helpers():
    assert strip_ansi("\x1b[94mhi\x1b[0m") == "hi" and visible_length("\x1b[94mhi\x1b[0m") == 2


def test_truncation():
    assert truncate_url("https://www.example.com/watch?v=abcdefghijkl", 25) == "example.com/watch?v=ab..."
    assert truncate_tail("/very/long/folder/name", 14) == "...folder/name"
    assert truncate_url("https://a.b", 25) == "a.b"


def test_boxes_have_aligned_borders(capsys, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    display = DisplayQuery()
    display.show_single({"id": 7, "location": "/x"})
    display.show_not_found(8, 3)
    display.show_playlist({"id": 9, "playlist_title": "PL", "total_videos": 5, "downloaded_count": 2, "location": "/some/where"})
    lines = capsys.readouterr().out.splitlines()
    for rule, row in ((lines[0], lines[1]), (lines[3], lines[4]), (lines[6], lines[7])):
        assert len(rule) == len(row), (rule, row)  # the right border used to be one column short


def test_downloads_table(capsys, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    result = {
        "has_playlist": True,
        "entries": [
            {"id": 1, "url": "https://youtu.be/abc", "status": "error", "percent_str": "3%"},
            {"id": 2, "playlist_url": "https://p", "status": "downloading", "downloaded_count": 1,
             "playlist_count": 4, "total_videos": 4},
        ],
    }
    DisplayQuery().show_downloads_table(result)
    out = capsys.readouterr().out
    assert "Done" in out and "25.0%" in out and "youtu.be/abc" in out
    widths = {len(line) for line in out.splitlines()}
    assert len(widths) == 1  # every line of the table has the same width


def test_empty_table(capsys):
    DisplayQuery().show_downloads_table({"entries": []})
    assert "No downloads found" in capsys.readouterr().out
