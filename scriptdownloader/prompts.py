"""Interactive prompts.

This replaces the numbered "1) / 2)" selection boxes: a prompt shows a label, an
optional default in brackets, and supports Tab completion through ``readline``
when it is available. When the session is non-interactive (no TTY, or ``--yes``)
prompts return their default instead of blocking, or fail with a clear message
when there is no default.
"""

from __future__ import annotations

import glob
import os
from contextlib import contextmanager
from typing import Callable, Iterator, List, Mapping, Optional, Sequence

from .errors import InputError, UserCancelled

Completer = Callable[[str], List[str]]


def choices_completer(options: Sequence[str]) -> Completer:
    return lambda text: [option for option in options if option.startswith(text)]


def path_completer(extra: Sequence[str] = ()) -> Completer:
    """Complete directories, with ``extra`` (e.g. saved locations) offered first."""
    home = os.path.expanduser("~")

    def complete(text: str) -> List[str]:
        matches = [item for item in extra if item.startswith(text)]
        for path in sorted(glob.glob(os.path.expanduser(text) + "*")):
            if not os.path.isdir(path):
                continue
            shown = path + os.sep
            if text.startswith("~") and shown.startswith(home):
                shown = "~" + shown[len(home):]
            if shown not in matches:
                matches.append(shown)
        return matches

    return complete


@contextmanager
def _tab_completion(completer: Optional[Completer]) -> Iterator[None]:
    """Install ``completer`` for the duration of one ``input()`` call."""
    if completer is None:
        yield
        return
    try:
        import readline
    except ImportError:  # e.g. some minimal Python builds
        yield
        return

    previous_completer = readline.get_completer()
    previous_delims = readline.get_completer_delims()
    candidates: List[str] = []

    def readline_completer(text: str, state: int) -> Optional[str]:
        if state == 0:
            candidates[:] = completer(text)
        return candidates[state] if state < len(candidates) else None

    readline.set_completer(readline_completer)
    readline.set_completer_delims("\n")
    readline.parse_and_bind("tab: complete")
    try:
        yield
    finally:
        readline.set_completer(previous_completer)
        readline.set_completer_delims(previous_delims)


class Prompter:
    def __init__(self, interactive: bool = True, input_fn: Callable[[str], str] = input) -> None:
        self.interactive = interactive
        self._input = input_fn

    # ----------------------------------------------------------------- basics
    def _read(self, prompt: str, completer: Optional[Completer] = None) -> str:
        try:
            with _tab_completion(completer):
                return self._input(prompt).strip()
        except EOFError as exc:
            raise UserCancelled("Input closed — cancelled.") from exc

    def ask(
        self,
        label: str,
        default: Optional[str] = None,
        *,
        completer: Optional[Completer] = None,
        allow_empty: bool = False,
    ) -> str:
        """Ask for free text. Enter accepts ``default`` when there is one."""
        if not self.interactive:
            if default is not None:
                return default
            raise InputError(f"{label} is required (running non-interactively).")
        suffix = f" [{default}]" if default else ""
        while True:
            answer = self._read(f"{label}{suffix}: ", completer)
            if answer:
                return answer
            if default is not None:
                return default
            if allow_empty:
                return ""
            print("❌ A value is required.")

    def ask_choice(self, label: str, choices: Mapping[str, str], default: Optional[str] = None) -> str:
        """Pick one key from ``choices`` (key -> description). Unique prefixes are accepted."""
        if not self.interactive:
            if default is not None:
                return default
            raise InputError(f"{label} is required (running non-interactively).")

        width = max(len(key) for key in choices)
        print(f"{label} (Tab completes):")
        for key, description in choices.items():
            marker = " (default)" if key == default else ""
            print(f"  {key:<{width}}  {description}{marker}")

        completer = choices_completer(list(choices))
        while True:
            answer = self.ask(label, default, completer=completer)
            matches = [key for key in choices if key == answer] or [
                key for key in choices if key.startswith(answer)
            ]
            if len(matches) == 1:
                return matches[0]
            print(f"❌ Choose one of: {', '.join(choices)}")

    def ask_int(self, label: str, default: Optional[int] = None, minimum: Optional[int] = None) -> int:
        while True:
            raw = self.ask(label, None if default is None else str(default))
            try:
                value = int(raw)
            except ValueError:
                if not self.interactive:
                    raise InputError(f"{label} must be a whole number, got {raw!r}.") from None
                print("❌ Please enter a whole number.")
                continue
            if minimum is not None and value < minimum:
                if not self.interactive:
                    raise InputError(f"{label} must be {minimum} or greater.")
                print(f"❌ Must be {minimum} or greater.")
                continue
            return value

    def confirm(self, question: str, default: bool = False) -> bool:
        if not self.interactive:
            return default
        hint = "Y/n" if default else "y/N"
        answer = self._read(f"{question} [{hint}]: ").lower()
        if not answer:
            return default
        return answer in ("y", "yes")
