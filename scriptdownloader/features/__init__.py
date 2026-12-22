"""Optional features and the registry that plugs them into the application.

To **add** a feature: create a package that exposes ``FEATURE`` (see
:mod:`scriptdownloader.features.base`) and add it to ``FEATURES`` below.
To **remove** one: delete its package and its line here. Nothing else changes —
commands, ``--help``, Tab completion, handlers and menu entries all follow.
"""

from __future__ import annotations

from typing import Dict, Tuple

from ..cli.model import Command
from . import channel, prepare
from .base import Feature, Handler, HandlerKey, MenuEntry

#: Order matters only for display: it is the order commands and menu entries appear in.
FEATURES: Tuple[Feature, ...] = (
    channel.FEATURE,
    prepare.FEATURE,
)


def feature_commands() -> Tuple[Command, ...]:
    return tuple(command for feature in FEATURES for command in feature.commands)


def feature_handlers() -> Dict[HandlerKey, Handler]:
    handlers: Dict[HandlerKey, Handler] = {}
    for feature in FEATURES:
        for key, handler in feature.handlers.items():
            if key in handlers:
                raise ValueError(f"feature {feature.name!r} redefines the handler for {key}")
            handlers[key] = handler
    return handlers


def feature_menu_entries(menu: str) -> Tuple[MenuEntry, ...]:
    return tuple(entry for feature in FEATURES for entry in feature.menu_entries if entry.menu == menu)


__all__ = ["FEATURES", "Feature", "MenuEntry", "feature_commands", "feature_handlers", "feature_menu_entries"]
