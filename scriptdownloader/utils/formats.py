"""Quality presets and their translation to yt-dlp format selectors.

Raw yt-dlp format IDs (e.g. ``137``, ``h264_540p_299944-0``) are NOT stable
across videos or platforms — Facebook and TikTok generate a new random ID per
video — so picking one and reusing it breaks on the next download. Quality
presets instead map to a yt-dlp format *selector* plus a ``format_sort`` rule
that yt-dlp re-resolves against whatever the current video really offers.

``res:<n>`` works for landscape and portrait video alike (YouTube vs. Reels /
TikTok), unlike a strict ``height<=n`` filter, which silently matches nothing on
portrait video. ``proto`` is a tiebreaker that prefers direct https formats over
m3u8 streams, which tend to download more reliably.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from ..cli.prompts import Prompter

QUALITY_PRESETS: Dict[str, Dict[str, object]] = {
    "best": {"label": "Best available quality", "format": "bv*+ba/b", "sort": None},
    "720p": {"label": "Medium quality (720p), recommended", "format": "bv*+ba/b", "sort": ["res:720", "proto"]},
    "480p": {"label": "Low quality (480p), saves space", "format": "bv*+ba/b", "sort": ["res:480", "proto"]},
    "audio": {"label": "Audio only", "format": "ba/b", "sort": None},
}

DEFAULT_QUALITY = "720p"
CUSTOM_KEY = "custom"


def quality_descriptions() -> Dict[str, str]:
    """``{preset: human description}`` — shared by prompts, ``--help`` and completion."""
    return {key: str(preset["label"]) for key, preset in QUALITY_PRESETS.items()}


class FormatsManager:
    def __init__(self, prompter: Prompter) -> None:
        self._prompter = prompter

    def choose(self, requested: Optional[str] = None) -> str:
        """Return ``requested`` if given, otherwise ask (or use the default non-interactively)."""
        if requested:
            return requested
        choices = dict(quality_descriptions())
        choices[CUSTOM_KEY] = "Enter a yt-dlp format ID / selector manually"
        picked = self._prompter.ask_choice("Quality", choices, default=DEFAULT_QUALITY)
        if picked != CUSTOM_KEY:
            return picked
        # Intentionally not saved for reuse: raw IDs are video-specific.
        return self._prompter.ask("Format ID or selector")

    @staticmethod
    def resolve(format_value: str) -> Tuple[str, Optional[List[str]]]:
        """Translate a preset key (or pass a raw selector through) into
        ``(yt-dlp format selector, optional format_sort list)``.

        Anything that is not a known preset — a manually typed selector, or a
        legacy value stored in old history — is passed to yt-dlp untouched.
        """
        preset = QUALITY_PRESETS.get(format_value)
        if preset:
            return str(preset["format"]), preset["sort"]  # type: ignore[return-value]
        return format_value, None
