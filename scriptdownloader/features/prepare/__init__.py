"""Feature: turn a video's subtitles into timestamped chunk files + meta.json for study notes.

Adapted from the standalone ``yt_prepare`` tool. Naming of folders and files is rule based
(:class:`~scriptdownloader.features.prepare.naming.NamingRules`) and the output goes to the
same download folder the user picks for any other download.
"""

from ..base import Feature, MenuEntry
from . import handlers
from .spec import COMMANDS

FEATURE = Feature(
    name="prepare",
    summary="Subtitles -> chunk files + meta.json for study notes, with configurable naming rules",
    commands=COMMANDS,
    handlers={("prepare", None): handlers.prepare},
    menu_entries=(MenuEntry("other", "Prepare Subtitle Chunks (study notes)", handlers.prepare_from_menu),),
)
