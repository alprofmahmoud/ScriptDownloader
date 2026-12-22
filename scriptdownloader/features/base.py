"""The contract between the core and an optional feature.

A *feature* is a self-contained package that adds one capability (a download
mode, a post-processing tool, ...). It plugs into the application in exactly
three places, all declared on one :class:`Feature` object:

* ``commands``      — what the command line gains (also drives ``--help`` and Tab completion);
* ``handlers``      — what runs for each of those commands;
* ``menu_entries``  — optional entries in the classic numbered menus (``sdv menu``).

The core knows nothing else about a feature, so adding one means writing a
package and listing it in ``features/__init__.py``; removing one means deleting
the package and that line.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, Mapping, Optional, Set, Tuple

from ..cli.model import Command

if TYPE_CHECKING:  # the App is only needed for annotations; importing it here would be circular
    from ..app import App

Handler = Callable[["App", argparse.Namespace], bool]
#: ``(command, subcommand)`` — ``subcommand`` is ``None`` for a leaf command.
HandlerKey = Tuple[str, Optional[str]]


@dataclass(frozen=True)
class MenuEntry:
    """One line a feature adds to a classic menu (``menu`` is the menu's key, e.g. ``"other"``)."""

    menu: str
    label: str
    action: Callable[["App"], object]


@dataclass(frozen=True)
class Feature:
    name: str
    summary: str
    commands: Tuple[Command, ...] = ()
    handlers: Mapping[HandlerKey, Handler] = field(default_factory=dict)
    menu_entries: Tuple[MenuEntry, ...] = ()

    def __post_init__(self) -> None:
        # Fail at import time, not when a user first runs the command.
        declared: Set[HandlerKey] = {(command.name, None) for command in self.commands if not command.is_group}
        for command in self.commands:
            declared.update((command.name, sub.name) for sub in command.subcommands)
            if command.is_group and command.default:
                declared.add((command.name, None))
        missing = declared - set(self.handlers)
        unknown = set(self.handlers) - declared
        if missing or unknown:
            raise ValueError(
                f"feature {self.name!r}: handlers do not match commands "
                f"(no handler for {sorted(missing)}, no command for {sorted(unknown)})"
            )
