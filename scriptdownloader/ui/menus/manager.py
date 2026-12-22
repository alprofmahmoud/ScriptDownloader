"""Navigation between the menus (main -> sub-menu -> back)."""

from __future__ import annotations

import traceback
from typing import Dict, List

from ...errors import ScriptDownloaderError
from ..colors import Color, colorize
from .menu import Menu


class MenuManager:
    ROOT = "quick"

    def __init__(self, menus: Dict[str, Menu]) -> None:
        self._menus = menus
        self._current = self.ROOT
        self._stack: List[str] = []
        self._running = True

    def _switch_to(self, name: str) -> None:
        if name not in self._menus:
            print(f"❌ Unknown menu: {name}")
            return
        self._stack.append(self._current)
        self._current = name
        print(f"📋 Switched to {colorize(name, Color.CYAN)} menu")

    def _go_back(self) -> None:
        if self._stack:
            self._current = self._stack.pop()
            print("⬅️ Going back...")
        else:
            print("⬅️ Already at the main menu.")
            self._running = False

    def _handle(self, result: str) -> None:
        if result == "back":
            self._go_back()
        elif result == "exit":
            self._running = False
        elif result.startswith("switch:"):
            self._switch_to(result.split(":", 1)[1])
        else:
            print(f"❗ Unknown result: {result}")

    def run(self) -> None:
        print("🚀 Starting menu...")
        while self._running:
            try:
                result = self._menus[self._current].run()
                if result is not None:
                    self._handle(result)
            except KeyboardInterrupt:
                print("\nInterrupted by user (Ctrl+C).")
                break
            except ScriptDownloaderError as exc:
                print(f"❌ {exc}")  # an expected problem: stay in the menu
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                print(f"❌ Error: {exc}")
                break
        print("\n✅ Menu closed")
