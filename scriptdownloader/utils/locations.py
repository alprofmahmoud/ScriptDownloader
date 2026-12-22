"""Download folders: resolving paths and remembering recently used ones."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from ..cli.prompts import Prompter, path_completer
from ..errors import InputError


def shorten_path_for_display(path: Optional[str]) -> Optional[str]:
    """Show paths relative to the home folder (``/home/me/Videos`` -> ``Videos``)."""
    if not path:
        return path
    home = os.path.expanduser("~")
    if path == home:
        return "~"
    if path.startswith(home + os.sep):
        return path[len(home) + 1:]
    return path


def resolve_location(raw: str, root: Path) -> str:
    """Turn user input into an absolute folder path.

    ``~`` is expanded; a relative path is placed under ``root`` (``~/Downloads``),
    which is where the tool has always put relative locations.
    """
    expanded = Path(os.path.expanduser(raw.strip()))
    if not expanded.is_absolute():
        expanded = root / expanded
    return os.path.normpath(str(expanded))


class LocationsManager:
    def __init__(self, file_path: Path, default_dir: Path, prompter: Prompter, max_saved: int = 12) -> None:
        self._file = Path(file_path)
        self._default = Path(default_dir)
        self._prompter = prompter
        self._max_saved = max_saved

    # ----------------------------------------------------------------- storage
    @property
    def saved(self) -> List[str]:
        """Saved folders, oldest first. Missing/unreadable file means none."""
        try:
            lines = self._file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [resolve_location(line, self._default) for line in lines if line.strip()]

    def _write_saved(self, locations: List[str]) -> None:
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            self._file.write_text("".join(f"{loc}\n" for loc in locations), encoding="utf-8")
        except OSError as exc:
            print(f"❗ Could not save the locations list: {exc}")

    def remember(self, location: str) -> bool:
        """Add ``location`` to the saved list (oldest entry is dropped past the limit)."""
        current = self.saved
        if location in current or location == self.default_location():
            return False
        current.append(location)
        self._write_saved(current[-self._max_saved:])
        return True

    # --------------------------------------------------------------- selection
    def default_location(self) -> str:
        return os.path.normpath(str(self._default))

    def _ensure_dir(self, location: str) -> str:
        try:
            os.makedirs(location, exist_ok=True)
        except OSError as exc:
            raise InputError(f"Cannot create directory {location}: {exc}") from exc
        return location

    def choose(self, requested: Optional[str] = None) -> str:
        """Return an existing absolute folder.

        Uses ``requested`` when given (and remembers it), otherwise asks — or
        falls back to the default folder when running non-interactively.
        """
        if requested:
            location = self._ensure_dir(resolve_location(requested, self._default))
            self.remember(location)
            return location

        default = self._ensure_dir(self.default_location())
        saved = self.saved
        if self._prompter.interactive and saved:
            print("Saved locations: " + ", ".join(shorten_path_for_display(loc) or loc for loc in saved))
        answer = self._prompter.ask(
            "Download folder",
            shorten_path_for_display(default),
            completer=path_completer(saved),
        )
        if answer == shorten_path_for_display(default):
            return default
        location = self._ensure_dir(resolve_location(answer, self._default))
        self.remember(location)
        return location
