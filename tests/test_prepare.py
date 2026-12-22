import json
from pathlib import Path

import pytest

from scriptdownloader.app import App
from scriptdownloader.cli.parser import build_parser
from scriptdownloader.cli.prompts import Prompter
from scriptdownloader.errors import InputError
from scriptdownloader.features.prepare import handlers, pipeline
from scriptdownloader.features.prepare.chunking import Segment, make_segments, split_range
from scriptdownloader.features.prepare.client import SubtitleChoice, select_subtitles
from scriptdownloader.features.prepare.naming import (
    NamingRules, clean_text, has_layer_prefix, make_labels_unique, safe_segment, validate_course_id)
from scriptdownloader.features.prepare.output import write_chunks
from scriptdownloader.features.prepare.rules_store import RulesStore
from scriptdownloader.features.prepare.settings import PrepareConfig, SplitRules, parse_number_set
from scriptdownloader.features.prepare.subtitles import TimedLine, format_time, group_into_blocks, parse_vtt

TITLE = "Lecture 1: Course Overview + Introduction to the Shell"


def ts(s):
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}.000"


def make_vtt(total, step=5):
    out = ["WEBVTT", ""]
    for i in range(0, total, step):
        out += [f"{ts(i)} --> {ts(i + step)}", f"line number {i}", ""]
    return "\n".join(out)


# ---------------------------------------------------------------- naming rules
def test_default_rules_follow_the_study_assistant_convention():
    rules = NamingRules()
    assert rules.video_stem("L3-Missing", 1, TITLE, "p") == "L3-Missing-Lec01-course-overview-introduction-to-the-shell"
    assert rules.layout_path("L3-Missing", "pl") == Path("L3-Missing/pl/_chunks")
    assert rules.chunk_file(3) == "chunk03.txt"
    assert rules.slug("Lecture 3:") == "untitled"


def test_every_naming_rule_can_be_changed():
    rules = NamingRules(
        video="{no:03d}_{course}_{title}", layout="{playlist}", chunk="part-{n}",
        separator="_", case="keep", lecture_prefix="keep", max_title_length=15,
    )
    assert rules.video_stem("C", 7, "Lecture 1: Hello World Again", "pl") == "007_C_Lecture_1_Hello"
    assert rules.slug("Lecture 1: Hello World") == "Lecture_1_Hello"  # case kept, prefix kept, cut at 15
    assert rules.layout_path("C", "pl") == Path("pl")
    assert rules.chunk_file(2) == "part-2.txt"
    assert NamingRules(separator="_").slug("A b-c") == "a_b_c"


def test_updated_ignores_values_that_were_not_given():
    base = NamingRules(separator="_")
    assert base.updated(separator=None, case="keep").separator == "_"
    assert base.updated(case="keep").case == "keep"


@pytest.mark.parametrize("change, message", [
    ({"video": "{nope}-{no}"}, "unknown placeholder"),
    ({"video": "{title}"}, "must contain {no}"),
    ({"video": "{no:zz}"}, "cannot be filled in"),
    ({"layout": "/abs/{course}"}, "relative"),
    ({"layout": "../{course}"}, "relative"),
    ({"layout": "static"}, "must contain"),
    ({"chunk": "part"}, "must contain {n}"),
    ({"separator": "ab"}, "ONE character"),
    ({"separator": "a"}, "ONE character"),
    ({"case": "upper"}, "case"),
    ({"lecture_prefix": "x"}, "lecture-prefix"),
    ({"max_title_length": 3}, "at least 10"),
])
def test_bad_rules_fail_with_a_clear_message(change, message):
    with pytest.raises(ValueError, match=message):
        NamingRules(**change)


def test_rendered_names_can_never_leave_their_folder():
    rules = NamingRules(video="{course}_{no}_{title}")
    stem = rules.video_stem("..", 1, "../../etc/passwd", "x")
    assert "/" not in stem and "\\" not in stem and stem not in ("", ".", "..")
    assert ".." not in rules.layout_path("..", "../..").parts
    assert safe_segment("..") == "untitled" and safe_segment("a/b\\c") == "abc"


def test_rules_describe_and_round_trip():
    rules = NamingRules(separator="_")
    assert NamingRules.from_dict({**rules.to_dict(), "unknown": 1}) == rules
    assert "separator" in rules.describe() and "example:" in rules.describe()


def test_text_helpers():
    assert clean_text("a\u200eb\u2066c\ufeff d") == "abc d"
    validate_course_id("L3-Missing")
    with pytest.raises(ValueError):
        validate_course_id("bad/id")
    assert has_layer_prefix("L3-X") and not has_layer_prefix("Math")
    assert make_labels_unique(["A", "A", "B"]) == ["A", "A - 2", "B"]


def test_rules_store_saves_loads_resets_and_survives_corruption(tmp_path, capsys):
    store = RulesStore(tmp_path / "sub" / "rules.json")
    assert store.load() == NamingRules() and store.reset() is False
    store.save(NamingRules(separator="_"))
    assert store.load().separator == "_"
    assert store.reset() is True and store.load() == NamingRules()
    store.path.parent.mkdir(exist_ok=True)
    store.path.write_text('{"separator": "ab"}')  # fails validation
    assert store.load() == NamingRules()
    assert "Ignoring the saved naming rules" in capsys.readouterr().out


def test_parse_number_set():
    assert parse_number_set("3,5-7") == frozenset({3, 5, 6, 7})
    for bad in ("", "x", "5-3", "0"):
        with pytest.raises(ValueError):
            parse_number_set(bad)


# --------------------------------------------------------- splitting / subtitles
def test_split_rules():
    assert split_range(0, 1440, SplitRules()) == [(0, 600), (600, 1440)]  # 24 min -> 10 + 14
    assert split_range(0, 900, SplitRules()) == [(0, 900)]
    assert split_range(0, 1860, SplitRules())[-1] == (1200, 1860)
    with pytest.raises(ValueError):
        SplitRules(chunk_min=0)


def test_segments_labels_and_mode():
    segments, mode = make_segments(None, 1440, 1400, SplitRules())
    assert [s.label for s in segments] == ["Part 1", "Part 2"] and mode == "10min"
    assert make_segments(None, 300, 290, SplitRules())[0][0].label == "Full video"
    chapters = [{"start_time": 0, "end_time": 1440, "title": "Intro"}]
    segments, mode = make_segments(chapters, 1440, 1400, SplitRules())
    assert [s.label for s in segments] == ["Intro (1/2)", "Intro (2/2)"] and mode == "chapters"


def test_subtitle_parsing_and_selection():
    assert format_time(65) == "01:05" and format_time(4445) == "1:14:05"
    vtt = ("WEBVTT\n\n00:00:00.000 --> 00:00:04.000\nhello <c>world</c>\n\n"
           "00:00:05.000 --> 00:00:09.000\nhello world\nsecond &amp; line\n")
    assert parse_vtt(vtt) == [TimedLine(0.0, "hello world"), TimedLine(5.0, "second & line")]
    lines = [TimedLine(0, "a"), TimedLine(10, "b"), TimedLine(25, "c")]
    assert group_into_blocks(lines, 20) == [TimedLine(0, "a b"), TimedLine(25, "c")]
    assert select_subtitles({"subtitles": {"en-US": []}, "automatic_captions": {"en": []}}, "en") == SubtitleChoice("manual", "en-US")
    assert select_subtitles({"automatic_captions": {"en": []}}, "en") == SubtitleChoice("auto", "en")
    assert select_subtitles({}, "en") is None


def test_chunk_files_use_the_rule_and_old_ones_are_removed(tmp_path):
    lines = [TimedLine(599, "before"), TimedLine(601, "after")]
    segments = [Segment(0, 600, "One"), Segment(600, 1200, "Two")]
    (tmp_path / "chunk09.txt").write_text("old default")
    (tmp_path / "meta.json").write_text(json.dumps({"chunks": [{"file": "old-1.txt"}, {"file": "../escape.txt"}]}))
    (tmp_path / "old-1.txt").write_text("old custom")
    (tmp_path.parent / "escape.txt").write_text("must survive")

    chunks = write_chunks(tmp_path, "T", segments, lines, 20, NamingRules(chunk="part-{n}"))

    assert [c.file for c in chunks] == ["part-1.txt", "part-2.txt"]
    assert not (tmp_path / "chunk09.txt").exists() and not (tmp_path / "old-1.txt").exists()
    assert (tmp_path.parent / "escape.txt").exists()
    assert "before" in (tmp_path / "part-1.txt").read_text() and "after" not in (tmp_path / "part-1.txt").read_text()


# ---------------------------------------------------------------------- pipeline
class FakeClient:
    def __init__(self, entries, info, vtt):
        self.entries, self.info, self.vtt = entries, info, vtt

    def list_entries(self, url):
        return "My Playlist", self.entries

    def video_info(self, url):
        return self.info

    def download_subtitles(self, url, video_id, choice):
        return self.vtt


def video_info(**extra):
    return {"id": "abc", "title": TITLE, "webpage_url": "https://youtu.be/abc", "duration": 1440,
            "chapters": None, "subtitles": {"en": [{}]}, "automatic_captions": {}, **extra}


def flat():
    return {"id": "abc", "title": TITLE, "url": "https://youtu.be/abc"}


def test_pipeline_end_to_end_numbering_skip_and_manual_split(tmp_path):
    client = FakeClient([None, flat()], video_info(), make_vtt(1440))
    config = PrepareConfig(url="x", course_id="L3-Missing", root=tmp_path)
    prompter = Prompter(interactive=False)

    summary = pipeline.run(config, prompter, client)

    assert (summary.prepared, summary.failed) == ([2], [1])
    folder = tmp_path / "L3-Missing" / "my-playlist" / "_chunks" / "L3-Missing-Lec02-course-overview-introduction-to-the-shell"
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert (meta["video_no"], meta["split"], meta["subtitle_type"], meta["spot_check"]) == (2, "10min", "manual", None)
    assert meta["chunks"][0] == {"file": "chunk01.txt", "start": "00:00", "end": "10:00", "label": "Part 1"}
    assert meta["chunks"][1]["end"] == "24:00"
    assert "[00:00] line number 0" in (folder / "chunk01.txt").read_text()

    meta["split"] = "manual"  # the user edits the split by hand
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert pipeline.run(config, prompter, client).skipped == [2]
    assert json.loads((folder / "meta.json").read_text())["split"] == "manual"


def test_pipeline_uses_custom_naming_rules(tmp_path):
    rules = NamingRules(video="{no:03d}_{title}", layout="{course}", chunk="c{n}", separator="_")
    config = PrepareConfig(url="x", course_id="C1", root=tmp_path, naming=rules)
    pipeline.run(config, Prompter(interactive=False), FakeClient([flat()], video_info(), make_vtt(300)))
    folder = tmp_path / "C1" / "001_course_overview_introduction_to_the_shell"
    assert (folder / "c1.txt").exists() and (folder / "meta.json").exists()


def test_auto_captions_need_consent_or_the_auto_flag(tmp_path):
    info = video_info(subtitles={}, automatic_captions={"en": [{}]})
    client = FakeClient([flat()], info, make_vtt(300))
    quiet = Prompter(interactive=False)
    assert pipeline.run(PrepareConfig("x", "C", tmp_path), quiet, client).skipped == [1]
    assert pipeline.run(PrepareConfig("x", "C", tmp_path, auto_ok=True), quiet, client).prepared == [1]


def test_only_limits_the_videos(tmp_path):
    client = FakeClient([flat(), flat()], video_info(), make_vtt(300))
    config = PrepareConfig("x", "C", tmp_path, only=frozenset({2}))
    assert pipeline.run(config, Prompter(interactive=False), client).prepared == [2]


# ----------------------------------------------------------------- the command
@pytest.fixture
def app(settings):
    return App(settings, Prompter(interactive=False), offline=True)


def run_prepare(app, *argv):
    return handlers.prepare(app, build_parser().parse_args(["prepare", *argv]))


def test_output_goes_to_the_chosen_download_folder_not_a_fixed_one(app, settings, monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "YouTubeClient", lambda network: FakeClient([flat()], video_info(), make_vtt(300)))
    chosen = tmp_path / "Study"

    assert run_prepare(app, "https://youtu.be/x", "--course-id", "L3-X", "-o", str(chosen)) is True
    assert (chosen / "L3-X" / "my-playlist" / "_chunks").is_dir()
    assert str(chosen) in app.locations.saved  # remembered like any download folder

    # Without -o the normal default download folder is used (no more course_chunk_10).
    assert run_prepare(app, "https://youtu.be/x", "--course-id", "L3-Y") is True
    assert (settings.download_dir / "L3-Y").is_dir()
    assert not any("course_chunk" in str(p) for p in tmp_path.rglob("*"))


def test_a_url_and_course_id_are_required_when_not_interactive(app):
    with pytest.raises(InputError, match="URL is required"):
        run_prepare(app, "--course-id", "C")
    with pytest.raises(InputError, match="Course ID"):
        run_prepare(app, "https://youtu.be/x")


def test_failures_make_the_command_fail(app, monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "YouTubeClient", lambda network: FakeClient([None], video_info(), ""))
    assert run_prepare(app, "https://youtu.be/x", "--course-id", "C", "-o", str(tmp_path / "o")) is False


def test_rules_are_saved_shown_overridden_and_reset(app, settings, capsys):
    assert run_prepare(app, "--name-template", "{course}_{no}_{title}", "--separator", "_", "--save-rules") is True
    saved = json.loads((settings.data_dir / "prepare_rules.json").read_text())
    assert saved["video"] == "{course}_{no}_{title}" and saved["separator"] == "_"
    assert "Naming rules saved" in capsys.readouterr().out

    run_prepare(app, "--show-rules", "--case", "keep")  # flags override the saved rules for this run only
    shown = capsys.readouterr().out
    assert "{course}_{no}_{title}" in shown and "keep" in shown
    assert json.loads((settings.data_dir / "prepare_rules.json").read_text())["case"] == "lower"

    run_prepare(app, "--reset-rules")
    assert not (settings.data_dir / "prepare_rules.json").exists()
    assert "defaults apply" in capsys.readouterr().out


def test_saved_rules_apply_to_later_runs(app, settings, monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "YouTubeClient", lambda network: FakeClient([flat()], video_info(), make_vtt(300)))
    run_prepare(app, "--layout", "{playlist}", "--chunk-name", "p{n}", "--save-rules")
    run_prepare(app, "https://youtu.be/x", "--course-id", "C", "-o", str(tmp_path / "o"))
    folder = next((tmp_path / "o" / "my-playlist").iterdir())
    assert (folder / "p1.txt").exists()


def test_bad_rules_and_numbers_are_user_errors(app):
    with pytest.raises(InputError, match="unknown placeholder"):
        run_prepare(app, "--show-rules", "--name-template", "{x}-{no}")
    with pytest.raises(InputError, match="--only"):
        run_prepare(app, "https://youtu.be/x", "--course-id", "C", "--only", "abc")
    with pytest.raises(InputError, match="course-id"):
        run_prepare(app, "https://youtu.be/x", "--course-id", "bad/id")
