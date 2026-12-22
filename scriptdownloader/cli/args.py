"""Helpers that turn parsed command-line arguments into the plain objects the services use.

Kept free of heavy imports so feature handlers can use it without creating an
import cycle with :mod:`scriptdownloader.cli.handlers`.
"""

from __future__ import annotations

import argparse
from typing import Any, Dict

from ..constants import MOBILE_USER_AGENT
from ..downloads.models import DownloadPreferences
from .model import COMMON_OPTIONS, Command


def preferences_from_args(args: argparse.Namespace) -> DownloadPreferences:
    """The download preferences a command line expresses (missing flags stay ``None``/``False``)."""
    user_agent = getattr(args, "user_agent", None)
    if not user_agent and getattr(args, "mobile_ua", False):
        user_agent = MOBILE_USER_AGENT
    return DownloadPreferences(
        quality=getattr(args, "format", None) or getattr(args, "quality", None),
        output=getattr(args, "output", None),
        embed_thumbnail=getattr(args, "thumbnail", False),
        user_agent=user_agent,
        force=getattr(args, "force", False),
    )


def namespace_for(command: Command, **overrides: Any) -> argparse.Namespace:
    """A ``Namespace`` holding ``command``'s defaults, as if it had been run with no flags.

    Lets the classic menus call a command handler without building a command line.
    """
    values: Dict[str, Any] = {
        option.dest: (option.default if option.takes_value else False)
        for option in (command.options + COMMON_OPTIONS)
    }
    for positional in command.positionals:
        values[positional.name] = None
    values.update(overrides)
    return argparse.Namespace(**values)
