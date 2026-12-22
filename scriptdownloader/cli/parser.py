"""Builds the argparse parser from :mod:`scriptdownloader.cli.spec`."""

from __future__ import annotations

import argparse
from typing import Any, Dict

from .. import __version__
from .spec import COMMANDS, COMMON_OPTIONS, Command, Option, Positional, group_options


def _formatter(prog: str) -> argparse.HelpFormatter:
    return argparse.RawDescriptionHelpFormatter(prog, max_help_position=32, width=100)


def _epilog(command: Command) -> str:
    if not command.examples:
        return ""
    return "examples:\n" + "\n".join(f"  {line}" for line in command.examples)


def _add_option(parser: argparse.ArgumentParser, option: Option) -> None:
    kwargs: Dict[str, Any] = {"dest": option.dest, "help": option.help}
    if option.takes_value:
        kwargs["metavar"] = option.metavar
        kwargs["default"] = option.default
        if option.choices:
            kwargs["choices"] = list(option.choices)
        if option.type:
            kwargs["type"] = option.type
    else:
        kwargs["action"] = "store_true"
    parser.add_argument(*option.flags, **kwargs)


def _add_positional(parser: argparse.ArgumentParser, positional: Positional) -> None:
    kwargs: Dict[str, Any] = {"help": positional.help}
    if positional.optional:
        kwargs["nargs"] = "?"
    if positional.choices:
        kwargs["choices"] = list(positional.choices)
        kwargs["metavar"] = positional.name
    if positional.type:
        kwargs["type"] = positional.type
    parser.add_argument(positional.name, **kwargs)


def _add_command(subparsers: Any, command: Command) -> None:
    kwargs: Dict[str, Any] = {}
    if not command.hidden:  # omitting `help` keeps a command out of the listing
        kwargs["help"] = command.help
    parser = subparsers.add_parser(
        command.name,
        description=command.help,
        epilog=_epilog(command),
        formatter_class=_formatter,
        allow_abbrev=False,
        **kwargs,
    )
    if command.is_group:
        for option in group_options(command):  # e.g. `sdv history -s finished` == `sdv history list -s finished`
            _add_option(parser, option)
        nested = parser.add_subparsers(dest="subcommand", metavar="<subcommand>")
        for child in command.subcommands:
            _add_command(nested, child)
        return
    for option in command.options + COMMON_OPTIONS:
        _add_option(parser, option)
    for positional in command.positionals:
        _add_positional(parser, positional)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sdv",
        description="ScriptDownloader — download videos with yt-dlp, keep a synced history.",
        epilog=(
            "Run `sdv <command> --help` for the options of a command.\n"
            "Tab completion:  sdv setup      Health check:  sdv doctor"
        ),
        formatter_class=_formatter,
        allow_abbrev=False,
    )
    parser.add_argument("-V", "--version", action="version", version=f"sdv {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    for command in COMMANDS:
        _add_command(subparsers, command)
    return parser
