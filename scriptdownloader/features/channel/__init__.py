"""Feature: download a playlist as a season, or a whole channel as a show (Jellyfin layout + NFO)."""

from ..base import Feature, MenuEntry
from . import handlers
from .spec import COMMANDS

FEATURE = Feature(
    name="channel",
    summary="Playlist as a season / whole channel as a show, with NFO metadata for Jellyfin",
    commands=COMMANDS,
    handlers={
        ("season", None): handlers.season,
        ("channel", None): handlers.channel,
    },
    menu_entries=(
        MenuEntry("other", "Download Playlist as Season (Show/Season + NFO)", handlers.season_from_menu),
        MenuEntry("other", "Download Channel (all playlists, Show/Season + NFO)", handlers.channel_from_menu),
    ),
)
