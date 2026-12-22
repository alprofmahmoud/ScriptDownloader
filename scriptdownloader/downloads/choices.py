"""Fills in whatever the user did not specify (quality, destination folder)."""

from __future__ import annotations

from ..utils.formats import FormatsManager
from ..utils.locations import LocationsManager
from .models import DownloadChoices, DownloadPreferences


class ChoiceResolver:
    def __init__(self, formats: FormatsManager, locations: LocationsManager) -> None:
        self._formats = formats
        self._locations = locations

    def resolve(self, preferences: DownloadPreferences) -> DownloadChoices:
        """Quality first, then folder — the same order the old menus asked in."""
        format_value = self._formats.choose(preferences.quality)
        location = self._locations.choose(preferences.output)
        return DownloadChoices(format_value=format_value, location=location)
