"""URL validation and the "ask for a URL" prompt."""

from __future__ import annotations

from typing import Optional

from ..constants import URL_SCHEMES
from ..errors import InputError
from ..prompts import Prompter

QUIT_WORDS = ("q", "quit", "exit")


def is_valid_url_format(url: Optional[str]) -> bool:
    return url is not None and url.startswith(URL_SCHEMES)


def prompt_for_url(prompter: Prompter, allow_quit: bool = True, max_attempts: int = 3) -> Optional[str]:
    """Ask for a URL, allowing a few attempts. Returns ``None`` if the user quits."""
    quit_hint = " (or 'q' to quit)" if allow_quit else ""
    for attempt in range(1, max_attempts + 1):
        answer = prompter.ask(f"Enter URL{quit_hint}", allow_empty=True)
        if allow_quit and answer.lower() in QUIT_WORDS:
            print("👋 Exiting...")
            return None
        if not answer:
            print("❌ URL cannot be empty")
        elif not is_valid_url_format(answer):
            print("❌ Invalid URL format. Must start with http:// or https://")
        else:
            return answer
        remaining = max_attempts - attempt
        if remaining:
            print(f"❗{remaining} attempt(s) remaining")
    print("👋 Exiting...")
    return None


def resolve_url(url: Optional[str], prompter: Prompter) -> Optional[str]:
    """Return a valid URL: the one given, or one asked for interactively.

    Raises :class:`InputError` when a URL was *given* but is malformed, and
    returns ``None`` when the user chose to quit at the prompt.
    """
    if url:
        if not is_valid_url_format(url):
            raise InputError("Invalid URL. Must start with http:// or https://")
        return url
    if not prompter.interactive:
        raise InputError("A URL is required (running non-interactively).")
    return prompt_for_url(prompter)
