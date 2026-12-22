"""The plug-in contract: features add commands, handlers and menu entries without touching the core."""

import subprocess
import sys
from pathlib import Path

import pytest

from scriptdownloader.app import App
from scriptdownloader.cli import handlers as cli_handlers
from scriptdownloader.cli.args import namespace_for
from scriptdownloader.cli.model import Command, Option, Positional
from scriptdownloader.cli.parser import build_parser
from scriptdownloader.cli.prompts import Prompter
from scriptdownloader.cli.spec import COMMANDS, CORE_COMMANDS, walk
from scriptdownloader.features import FEATURES, feature_commands, feature_handlers, feature_menu_entries
from scriptdownloader.features.base import Feature, MenuEntry
from scriptdownloader.ui.menus import builder as menu_builder

ROOT = Path(__file__).resolve().parent.parent
LIGHT_COMMANDS = {"doctor", "setup", "completion", "__complete"}  # dispatched without the handlers module


def hello(app, args):
    return True


def test_command_names_are_unique_across_core_and_features():
    names = [command.name for command in COMMANDS]
    assert len(names) == len(set(names))
    assert {c.name for c in feature_commands()}.isdisjoint(c.name for c in CORE_COMMANDS)


def test_every_command_has_a_handler():
    missing = [
        command.name for command in COMMANDS
        if not command.is_group and command.name not in LIGHT_COMMANDS and (command.name, None) not in cli_handlers.HANDLERS
    ]
    assert missing == []


def test_features_are_registered_with_their_commands():
    assert [f.name for f in FEATURES] == ["channel", "prepare"]
    assert {c.name for c in feature_commands()} == {"season", "channel", "prepare"}
    assert set(feature_handlers()) == {("season", None), ("channel", None), ("prepare", None)}


def test_a_feature_with_mismatched_handlers_is_rejected_at_import_time():
    command = Command("hello", "Say hello")
    with pytest.raises(ValueError, match="no handler"):
        Feature("bad", "x", commands=(command,), handlers={})
    with pytest.raises(ValueError, match="no command"):
        Feature("bad", "x", commands=(command,), handlers={("hello", None): hello, ("ghost", None): hello})
    Feature("ok", "x", commands=(command,), handlers={("hello", None): hello})


def test_namespace_for_gives_defaults_like_an_empty_command_line():
    command = next(c for c in COMMANDS if c.name == "prepare")
    namespace = namespace_for(command)
    parsed = build_parser().parse_args(["prepare"])
    for option in command.options:
        assert getattr(namespace, option.dest) == getattr(parsed, option.dest), option.long_flag
    assert namespace.url is None


def test_menu_entries_are_numbered_after_the_core_ones(settings, monkeypatch):
    app = App(settings, Prompter(interactive=False), offline=True)
    extra = MenuEntry("other", "Extra thing", lambda a: calls.append(a) or True)
    calls = []
    monkeypatch.setattr(menu_builder, "feature_menu_entries", lambda menu: (extra,) if menu == "other" else ())

    menu = menu_builder.MenuBuilder(app)._other_menu(menu_builder.DownloadPreferences())

    assert list(menu.options)[-3:] == ["5", "r", "e"] and menu.options["5"] == "Extra thing"
    menu.actions["5"]()
    assert calls == [app]


def test_real_menu_lists_every_feature_entry(settings):
    app = App(settings, Prompter(interactive=False), offline=True)
    menu = menu_builder.MenuBuilder(app)._other_menu(menu_builder.DownloadPreferences())
    labels = list(menu.options.values())
    for entry in feature_menu_entries("other"):
        assert entry.label in labels
    assert list(menu.options)[-2:] == ["r", "e"]


def test_walk_includes_feature_commands():
    assert {"season", "channel", "prepare"} <= {path[0] for path, _c in walk()}


def test_light_commands_import_without_heavy_dependencies():
    """`sdv doctor` must work when yt-dlp or requests is broken — so the whole CLI layer, features
    included, may not import them just to describe commands."""
    code = (
        "import sys\n"
        "for name in ('yt_dlp', 'requests', 'filelock'):\n"
        "    sys.modules[name] = None\n"
        "import scriptdownloader.cli.main, scriptdownloader.cli.spec, scriptdownloader.cli.completion\n"
        "import scriptdownloader.cli.doctor, scriptdownloader.cli.setup\n"
        "from scriptdownloader.cli.parser import build_parser\n"
        "build_parser().parse_args(['prepare', '--show-rules'])\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
