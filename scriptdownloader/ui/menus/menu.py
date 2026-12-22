"""A single boxed menu: renders itself, reads one choice, runs its action."""

from __future__ import annotations

from typing import Callable, Dict, Optional

MenuAction = Callable[[], Optional[str]]


class Menu:
    def __init__(self, title: str, options: Dict[str, str], actions: Dict[str, MenuAction]) -> None:
        self.title = title
        self.options = options
        self.actions = actions

    def _key_width(self) -> int:
        return max((len(key) for key in self.options), default=1)

    def _box_width(self) -> int:
        description_width = max([len(self.title)] + [len(text) for text in self.options.values()])
        return self._key_width() + 2 + 3 + description_width + 2

    def display(self) -> None:
        key_width = self._key_width()
        width = self._box_width() + 8
        key_column = key_width + 2
        line = f"+{'-' * key_column}+{'-' * (width - key_column - 3)}+"

        def row(content: str) -> str:
            return "|" + content + " " * (width - len(content) - 2) + "|"

        print(line)
        print(row(f" \\ {' ' * (key_width - 1)}| {self.title}"))
        print(line)
        for key, description in self.options.items():
            print(row(f" {key.rjust(key_width)} | {description}"))
        print(line)

    def run(self) -> Optional[str]:
        """Show the menu, run the chosen action and return its navigation result."""
        self.display()
        try:
            choice = input("Select an option: ").strip()
        except EOFError:
            return "exit"
        action = self.actions.get(choice) if choice in self.options else None
        if action is None:
            print("❌ Invalid option! Please try again.")
            return None
        return action()
