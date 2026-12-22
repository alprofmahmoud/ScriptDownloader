"""What runs for `sdv prepare` (and its menu entry)."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

from ...cli.args import namespace_for
from ...errors import InputError
from ...utils.validators import resolve_url
from .naming import has_layer_prefix, validate_course_id
from .rules_store import RulesStore
from .settings import NetworkOptions, PrepareConfig, SplitRules, parse_number_set

if TYPE_CHECKING:
    from ...app import App

RULES_FILE = "prepare_rules.json"


def _rules_store(app: "App") -> RulesStore:
    return RulesStore(app.settings.data_dir / RULES_FILE)


def _effective_rules(app: "App", args: argparse.Namespace):
    """Saved rules, overridden by whatever this command line says."""
    try:
        return _rules_store(app).load().updated(
            video=args.name_template,
            layout=args.layout,
            chunk=args.chunk_name,
            separator=args.separator,
            case=args.case,
            lecture_prefix=args.lecture_prefix,
            max_title_length=args.max_title_length,
        )
    except ValueError as exc:
        raise InputError(str(exc)) from exc


def _manage_rules(app: "App", args: argparse.Namespace) -> bool:
    """``--show-rules`` / ``--reset-rules`` / a bare ``--save-rules``: no download happens."""
    store = _rules_store(app)
    if args.reset_rules:
        print("Saved naming rules removed — defaults apply." if store.reset() else "No saved naming rules.")
        return True
    rules = _effective_rules(app, args)
    if args.save_rules:
        store.save(rules)
        print(f"Naming rules saved to {store.path}")
    print("Naming rules:\n" + rules.describe())
    return True


def _or_default(value, default):
    """``value`` unless the flag was not given; an explicit ``0`` must reach validation."""
    return default if value is None else value


def _config(app: "App", args: argparse.Namespace, url: str, rules) -> PrepareConfig:
    course_id = args.course_id or app.prompter.ask("Course ID (e.g. L3-Missing)")
    try:
        validate_course_id(course_id)
        if not has_layer_prefix(course_id):
            print(f"⚠️  course-id '{course_id}' has no L<number> prefix; the note's `layer` field is read from it.")
        location = app.locations.choose(args.output)  # the same folder choice as any download
        defaults = SplitRules()
        net = NetworkOptions()
        return PrepareConfig(
            url=url,
            course_id=course_id,
            root=Path(location),
            lang=args.lang or "en",
            auto_ok=args.auto,
            force=args.force,
            only=parse_number_set(args.only) if args.only else frozenset(),
            block_seconds=_or_default(args.block_seconds, 20),
            split=SplitRules(
                _or_default(args.chunk_min, defaults.chunk_min),
                _or_default(args.max_chunk_min, defaults.max_min),
                _or_default(args.min_tail_min, defaults.tail_min),
            ),
            network=NetworkOptions(
                args.cookies,
                args.cookies_from_browser,
                _or_default(args.sleep_requests, net.sleep_requests),
                _or_default(args.sleep_interval, net.sleep_interval),
                _or_default(args.max_sleep_interval, net.max_sleep_interval),
            ),
            naming=rules,
        )
    except ValueError as exc:
        raise InputError(str(exc)) from exc


def prepare(app: "App", args: argparse.Namespace) -> bool:
    if args.show_rules or args.reset_rules or (args.save_rules and not args.url):
        return _manage_rules(app, args)

    from .pipeline import run

    rules = _effective_rules(app, args)
    url = resolve_url(args.url, app.prompter)
    if url is None:
        return False
    config = _config(app, args, url, rules)
    if args.save_rules:
        _rules_store(app).save(rules)
        print(f"Naming rules saved to {_rules_store(app).path}")

    summary = run(config, app.prompter)
    print(
        f"\nprepared: {len(summary.prepared)} | skipped: {len(summary.skipped)} "
        f"| failed: {len(summary.failed)} {summary.failed or ''}"
    )
    if summary.failed and not (config.network.cookies or config.network.cookies_from_browser):
        print(
            "If the error was 'Sign in to confirm you're not a bot', run again with "
            "--cookies cookies.txt or --cookies-from-browser firefox (add --only to retry)."
        )
    return not summary.failed


def prepare_from_menu(app: "App") -> bool:
    """The classic menu entry: ask for everything, using the saved naming rules."""
    from .spec import COMMANDS

    return prepare(app, namespace_for(COMMANDS[0]))
