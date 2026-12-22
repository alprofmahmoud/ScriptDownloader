"""Declarative description of the whole command line.

This is the single source of truth: the argparse parser, ``--help`` text and the
bash/zsh/fish completion scripts are all generated from the objects below, so
adding an option here makes it appear everywhere at once.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, Iterator, Mapping, Optional, Tuple

from ..utils.formats import quality_descriptions

# What kind of value an option/positional takes (drives shell completion).
NONE = "none"
TEXT = "text"
INT = "int"
FILE = "file"
DIR = "dir"
LOCATION = "location"  # a folder: saved locations + directories
CHOICE = "choice"
ID = "id"  # a history ID
URL = "url"


@dataclass(frozen=True)
class Option:
    flags: Tuple[str, ...]
    help: str
    metavar: Optional[str] = None  # None => boolean flag
    kind: str = NONE
    choices: Optional[Mapping[str, str]] = None  # value -> description
    type: Optional[type] = None
    default: Any = None

    @property
    def takes_value(self) -> bool:
        return self.metavar is not None

    @property
    def long_flag(self) -> str:
        return max(self.flags, key=lambda flag: (flag.startswith("--"), len(flag)))

    @property
    def dest(self) -> str:
        return self.long_flag.lstrip("-").replace("-", "_")


@dataclass(frozen=True)
class Positional:
    name: str
    help: str
    optional: bool = False
    kind: str = TEXT
    choices: Optional[Mapping[str, str]] = None
    type: Optional[type] = None


@dataclass(frozen=True)
class Command:
    name: str
    help: str
    options: Tuple[Option, ...] = ()
    positionals: Tuple[Positional, ...] = ()
    subcommands: Tuple["Command", ...] = ()
    examples: Tuple[str, ...] = ()
    hidden: bool = False
    #: For groups: the subcommand that runs when none is given (its options are accepted too).
    default: Optional[str] = None

    @property
    def is_group(self) -> bool:
        return bool(self.subcommands)


# --------------------------------------------------------------------- shared
COMMON_OPTIONS: Tuple[Option, ...] = (
    Option(("--offline",), "Skip Supabase; use the local history only"),
    Option(("-y", "--yes"), "Never prompt: use defaults and answer yes"),
    Option(("--debug",), "Show full tracebacks on errors"),
)

ROOT_OPTIONS: Tuple[Option, ...] = (
    Option(("-h", "--help"), "Show help and exit"),
    Option(("-V", "--version"), "Show the version and exit"),
)

QUALITY_OPTION = Option(
    ("-q", "--quality"),
    "Quality preset (asked if omitted)",
    metavar="QUALITY",
    kind=CHOICE,
    choices=quality_descriptions(),
)

DOWNLOAD_OPTIONS: Tuple[Option, ...] = (
    QUALITY_OPTION,
    Option(("-f", "--format"), "Raw yt-dlp format ID/selector (overrides --quality)", metavar="SELECTOR", kind=TEXT),
    Option(("-o", "--output"), "Destination folder (asked if omitted)", metavar="DIR", kind=LOCATION),
    Option(("-t", "--thumbnail"), "Embed the video thumbnail in the file"),
    Option(("-A", "--mobile-ua"), "Send a mobile browser User-Agent"),
    Option(("-U", "--user-agent"), "Send a custom User-Agent", metavar="STRING", kind=TEXT),
)

RANGE_OPTIONS: Tuple[Option, ...] = (
    Option(("-s", "--start"), "First playlist video number (default 1)", metavar="N", kind=INT, type=int),
    Option(("-e", "--end"), "Last playlist video number (default: all)", metavar="N", kind=INT, type=int),
)

URL_POSITIONAL = Positional("url", "Video URL (asked for if omitted)", optional=True, kind=URL)

HISTORY_STATUSES: Dict[str, str] = {
    "incomplete": "Errors and unfinished downloads (default)",
    "finished": "Completed downloads",
    "error": "Failed downloads",
    "downloading": "Downloads in progress",
    "all": "Everything",
}

SHELLS: Dict[str, str] = {
    "bash": "Bash",
    "zsh": "Zsh",
    "fish": "Fish",
}
SHELL_TARGETS: Dict[str, str] = {**SHELLS, "all": "All supported shells"}

COMPLETION_ACTIONS: Dict[str, str] = {
    "bash": "Print the Bash completion script",
    "zsh": "Print the Zsh completion script",
    "fish": "Print the Fish completion script",
    "install": "Install completion for your shell",
    "uninstall": "Remove the installed completion",
}

# ------------------------------------------------------------------- commands
COMMANDS: Tuple[Command, ...] = (
    Command(
        "get",
        "Download a single video",
        options=DOWNLOAD_OPTIONS
        + (Option(("--force",), "Download again even if it is already in the history"),),
        positionals=(URL_POSITIONAL,),
        examples=(
            "sd get https://youtu.be/abc123 -q 720p",
            "sd get -q best -o ~/Videos        # asks for the URL afterwards",
            "sd get -q audio -t                # audio only, then paste the URL",
        ),
    ),
    Command(
        "formats",
        "List the formats a video offers",
        positionals=(URL_POSITIONAL,),
        examples=("sd formats https://youtu.be/abc123",),
    ),
    Command(
        "subs",
        "Download subtitles only",
        options=(
            Option(("-l", "--lang"), "Subtitle language code, e.g. en (asked if omitted)", metavar="CODE", kind=TEXT),
            Option(("--auto",), "Prefer auto-generated captions"),
            Option(("-o", "--output"), "Destination folder (asked if omitted)", metavar="DIR", kind=LOCATION),
        ),
        positionals=(URL_POSITIONAL,),
        examples=("sd subs https://youtu.be/abc123 -l en",),
    ),
    Command(
        "playlist",
        "Download a playlist (or a range of it)",
        options=DOWNLOAD_OPTIONS + RANGE_OPTIONS,
        positionals=(Positional("url", "Playlist URL (asked for if omitted)", optional=True, kind=URL),),
        examples=("sd playlist https://youtube.com/playlist?list=PL... -s 1 -e 10 -q 720p",),
    ),
    Command(
        "series",
        "Download a playlist as a TV series (Jellyfin layout)",
        options=DOWNLOAD_OPTIONS
        + (
            Option(("--year",), "Series year, e.g. 2021", metavar="YYYY", kind=INT),
            Option(("--season",), "Season number (default 1)", metavar="N", kind=INT, type=int),
        )
        + RANGE_OPTIONS,
        positionals=(Positional("url", "Playlist URL (asked for if omitted)", optional=True, kind=URL),),
        examples=("sd series https://youtube.com/playlist?list=PL... --year 2021 --season 1",),
    ),
    Command(
        "batch",
        "Download every URL in the pending-URLs file",
        options=DOWNLOAD_OPTIONS
        + (
            Option(("--file",), "URL list to consume (default: data/pending_urls.txt)", metavar="FILE", kind=FILE),
            Option(("--ask-each",), "Ask quality and folder again for every URL"),
            Option(("--list-formats",), "Print the available formats before each download"),
        ),
        examples=("sd batch -q 720p -o ~/Videos", "sd batch --file urls.txt --ask-each --list-formats"),
    ),
    Command(
        "history",
        "Browse and manage the download history",
        subcommands=(
            Command(
                "list",
                "Show history entries (default: incomplete ones)",
                options=(
                    Option(
                        ("-s", "--status"), "Which entries to show", metavar="STATUS", kind=CHOICE,
                        choices=HISTORY_STATUSES, default="incomplete",
                    ),
                    Option(("-n", "--limit"), "Show only the latest N entries", metavar="N", kind=INT, type=int),
                    Option(("--no-pager",), "Print the table instead of paging it"),
                ),
                examples=("sd history list -s finished -n 20",),
            ),
            Command(
                "redo",
                "Download an entry again by ID",
                positionals=(Positional("id", "History ID (see: sd history list)", kind=ID, type=int),),
                examples=("sd history redo 12",),
            ),
            Command(
                "rm",
                "Delete an entry by ID (also from Supabase)",
                positionals=(Positional("id", "History ID", kind=ID, type=int),),
                examples=("sd history rm 12 -y",),
            ),
            Command("sync", "Merge the local history with Supabase now"),
            Command(
                "export",
                "Save the whole history to a JSON file",
                positionals=(Positional("file", "Destination file (default: ./sd-history-<time>.json)", optional=True, kind=FILE),),
            ),
        ),
        examples=("sd history", "sd history list -s finished", "sd history redo 12"),
        default="list",
    ),
    Command("menu", "Open the classic numbered menus"),
    Command(
        "doctor",
        "Check dependencies, configuration, cloud sync and completion",
        options=(Option(("--fix",), "Apply the safe fixes (permissions, completion)"),),
    ),
    Command(
        "setup",
        "Link the sd command, fix PATH and install tab completion",
        options=(
            Option(("--bin-dir",), "Where to link the sd command", metavar="DIR", kind=DIR),
            Option(("--shell",), "Shell to configure (default: detected)", metavar="SHELL", kind=CHOICE, choices=SHELL_TARGETS),
            Option(("--no-completion",), "Do not install tab completion"),
            Option(("--no-modify-rc",), "Do not edit ~/.bashrc / ~/.zshrc"),
            Option(("--uninstall",), "Undo everything setup did"),
        ),
    ),
    Command(
        "completion",
        "Print or install shell completion",
        options=(
            Option(("--shell",), "Shell for install/uninstall (default: detected)", metavar="SHELL", kind=CHOICE, choices=SHELL_TARGETS),
        ),
        positionals=(
            Positional("action", "What to do", kind=CHOICE, choices=COMPLETION_ACTIONS),
        ),
        examples=("sd completion install", "sd completion bash > ~/.sd-completion.bash"),
    ),
    Command(
        "__complete",
        "Internal: dynamic completion values",
        positionals=(Positional("what", "What to list", kind=CHOICE, choices={"ids": "History IDs"}),),
        hidden=True,
    ),
)


# -------------------------------------------------------------------- helpers
def visible(commands: Tuple[Command, ...]) -> Tuple[Command, ...]:
    return tuple(command for command in commands if not command.hidden)


def effective_options(command: Command) -> Tuple[Option, ...]:
    """Options accepted by a leaf command: its own plus the common ones."""
    if command.is_group:
        return ()
    return command.options + COMMON_OPTIONS


def group_options(command: Command) -> Tuple[Option, ...]:
    """Options a group accepts directly, i.e. those of its default subcommand."""
    for child in command.subcommands:
        if child.name == command.default:
            return effective_options(child)
    return ()


def walk(
    commands: Tuple[Command, ...] = COMMANDS, prefix: Tuple[str, ...] = ()
) -> Iterator[Tuple[Tuple[str, ...], Command]]:
    """Yield ``(path, command)`` for every command, parents before children."""
    for command in commands:
        path = prefix + (command.name,)
        yield path, command
        yield from walk(command.subcommands, path)


def spec_fingerprint() -> str:
    """Short hash of everything completion depends on; stamped into generated scripts
    so ``sd doctor`` can tell when an installed script is out of date."""

    def describe_option(option: Option) -> Dict[str, Any]:
        return {
            "flags": option.flags,
            "help": option.help,
            "metavar": option.metavar,
            "kind": option.kind,
            "choices": dict(option.choices) if option.choices else None,
        }

    def describe(command: Command) -> Dict[str, Any]:
        return {
            "name": command.name,
            "help": command.help,
            "hidden": command.hidden,
            "options": [describe_option(o) for o in command.options],
            "positionals": [
                {"name": p.name, "kind": p.kind, "optional": p.optional,
                 "choices": dict(p.choices) if p.choices else None}
                for p in command.positionals
            ],
            "subcommands": [describe(c) for c in command.subcommands],
            "default": command.default,
        }

    payload = json.dumps(
        {
            "commands": [describe(c) for c in COMMANDS],
            "common": [describe_option(o) for o in COMMON_OPTIONS],
            "root": [describe_option(o) for o in ROOT_OPTIONS],
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
