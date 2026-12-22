"""Saves the user's naming rules so they apply to every later run (``--save-rules``)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .naming import NamingRules


class RulesStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> NamingRules:
        """The saved rules, or the built-in defaults when nothing valid is saved."""
        if not self._path.is_file():
            return NamingRules()
        try:
            return NamingRules.from_dict(json.loads(self._path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError) as exc:
            print(f"⚠️  Ignoring the saved naming rules ({self._path}): {exc}")
            return NamingRules()

    def save(self, rules: NamingRules) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(self._path.name + ".tmp")
        tmp.write_text(json.dumps(rules.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, self._path)

    def reset(self) -> bool:
        """Forget the saved rules. ``True`` if there was something to forget."""
        try:
            self._path.unlink()
            return True
        except FileNotFoundError:
            return False
