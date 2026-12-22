"""The classic numbered menus (``sdv menu``), built on top of the same :class:`App` services."""

from __future__ import annotations

import sys
from functools import partial
from typing import Callable, Dict, Optional

from ...app import App
from ...constants import MOBILE_USER_AGENT, Status
from ...downloads.models import DownloadPreferences
from ...errors import InputError
from ...features import feature_menu_entries
from .manager import MenuManager
from .menu import Menu, MenuAction


def _announce(title: str, run: Callable[[], object]) -> MenuAction:
    """Wrap ``run`` so it prints ``title`` first and never changes the menu."""

    def action() -> Optional[str]:
        print(title)
        run()
        return None

    return action


def _exit_program() -> Optional[str]:
    print("\nExiting ScriptDownloader. See you next time!")
    sys.exit(0)


class MenuBuilder:
    def __init__(self, app: App) -> None:
        self._app = app

    # ------------------------------------------------------------- actions
    def _incomplete_table(self) -> None:
        result = self._app.queries.query_by_status(Status.INCOMPLETE)
        self._app.display.show_downloads_table(result)

    def _show_incomplete_then_open_query_menu(self) -> Optional[str]:
        # Same definition of "incomplete" as the sub-menu's own action, so both
        # entry points show the same data.
        self._incomplete_table()
        return "switch:query"

    def _completed_paged(self) -> None:
        result = self._app.queries.query_by_status([Status.FINISHED])
        self._app.display.page_downloads_table(result, title="✅ Completed Downloads")

    def _download_by_id(self) -> None:
        self._app.single.redownload(self._app.prompter.ask_int("Enter ID", minimum=1))

    def _delete_by_id(self) -> None:
        entry_id = self._app.prompter.ask_int("Enter ID to delete", minimum=1)
        if not self._app.queries.delete_entry(entry_id):
            raise InputError(f"ID {entry_id} not found")
        print(f"Deleted item with ID: {entry_id}")

    # ---------------------------------------------------------------- menus
    def build(self) -> MenuManager:
        a = self._app
        defaults = DownloadPreferences()

        quick = Menu(
            "Individual Options",
            {
                "1": "Show Format List",
                "2": "Quick Download",
                "3": "Download Thumbnails",
                "4": "Show Incomplete Downloads",
                "5": "Download Subtitles",
                "0": "Other Options",
                "e": "Exit",
            },
            {
                "1": _announce("Show Format List", a.single.show_formats),
                "2": _announce("Quick Download", lambda: a.single.download(None, defaults)),
                "3": _announce(
                    "Thumbnails Download",
                    lambda: a.single.download(None, DownloadPreferences(embed_thumbnail=True)),
                ),
                "4": self._show_incomplete_then_open_query_menu,
                "5": _announce("Download Subtitles", lambda: a.subtitles.download()),
                "0": lambda: "switch:other",
                "e": _exit_program,
            },
        )
        query = Menu(
            "Actions on Query",
            {
                "1": "Show Completed Downloads (paged)",
                "2": "Show All Incomplete Downloads",
                "3": "Download by ID",
                "4": "Delete by ID",
                "r": "Back",
                "e": "Exit",
            },
            {
                "1": _announce("Completed Downloads (paged view)", self._completed_paged),
                "2": _announce("All incomplete", self._incomplete_table),
                "3": _announce("Download by ID", self._download_by_id),
                "4": _announce("Delete by ID", self._delete_by_id),
                "r": lambda: "back",
                "e": _exit_program,
            },
        )
        other = self._other_menu(defaults)
        load_from_file = Menu(
            "Load URLs from File Options",
            {
                "1": "Show Formats and Download",
                "2": "Download Best Format",
                "3": "Select Format",
                "r": "Back",
            },
            {
                "1": _announce("Show Formats List and Download", lambda: self._batch(ask_each=True, list_formats=True)),
                "2": _announce("Download Best Format", lambda: self._batch(DownloadPreferences(quality="best"))),
                "3": _announce("Select Format", lambda: self._batch()),
                "r": lambda: "back",
            },
        )
        return MenuManager({"quick": quick, "query": query, "other": other, "load_from_file": load_from_file})

    def _other_menu(self, defaults: DownloadPreferences) -> Menu:
        """The core entries, then one numbered entry for each feature that plugs into this menu."""
        a = self._app
        options = {
            "1": "Playlist Download",
            "2": "Download TV Series (Jellyfin Format)",
            "3": "Download by User Agent",
            "4": "Load URLs from File",
        }
        actions: Dict[str, MenuAction] = {
            "1": _announce("Playlist download", lambda: a.playlists.download(None, defaults)),
            "2": _announce("Download TV Series (Jellyfin Format)", lambda: a.playlists.download_series(None, defaults)),
            "3": _announce("Download by User Agent", self._download_by_user_agent),
            "4": lambda: "switch:load_from_file",
        }
        for number, entry in enumerate(feature_menu_entries("other"), start=len(options) + 1):
            options[str(number)] = entry.label
            actions[str(number)] = _announce(entry.label, partial(entry.action, a))
        options.update({"r": "Back", "e": "Exit"})
        actions.update({"r": lambda: "back", "e": _exit_program})
        return Menu("Other Options", options, actions)

    def _download_by_user_agent(self) -> None:
        self._app.single.download(None, DownloadPreferences(user_agent=MOBILE_USER_AGENT))

    def _batch(
        self,
        preferences: DownloadPreferences = DownloadPreferences(),
        *,
        ask_each: bool = False,
        list_formats: bool = False,
    ) -> None:
        self._app.batch.run(
            self._app.settings.pending_urls_file,
            preferences,
            ask_each=ask_each,
            list_formats=list_formats,
        )
