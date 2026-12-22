"""Subtitle-only downloads."""

from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

import yt_dlp

from ..cli.prompts import Prompter
from ..errors import InputError
from ..utils.locations import LocationsManager
from ..utils.validators import resolve_url
from .options import escape_template

SubtitleEntry = Tuple[str, bool]  # (language code, is_auto_generated)


class SubtitleDownloader:
    def __init__(self, locations: LocationsManager, prompter: Prompter) -> None:
        self._locations = locations
        self._prompter = prompter

    @staticmethod
    def list_subtitles(url: str) -> Optional[List[SubtitleEntry]]:
        """Available subtitles, human-made ones first. ``None`` when the lookup failed."""
        options = {"quiet": True, "no_warnings": True, "skip_download": True}
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:  # noqa: BLE001
            print(f"Could not fetch subtitle list: {exc}")
            return None
        manual = info.get("subtitles") or {}
        automatic = info.get("automatic_captions") or {}
        entries: List[SubtitleEntry] = [(lang, False) for lang in manual]
        entries += [(lang, True) for lang in automatic if lang not in manual]
        return entries

    def _pick(self, entries: List[SubtitleEntry], lang: Optional[str], prefer_auto: bool) -> SubtitleEntry:
        by_lang: Dict[str, SubtitleEntry] = {code: (code, auto) for code, auto in entries}
        if lang is None:
            descriptions = {
                code: "auto-generated" if auto else "manual" for code, auto in entries
            }
            lang = self._prompter.ask_choice("Subtitle language", descriptions)
        if lang not in by_lang:
            raise InputError(f"No '{lang}' subtitles. Available: {', '.join(by_lang)}")
        code, auto = by_lang[lang]
        return code, auto or prefer_auto

    def download(
        self,
        url: Optional[str] = None,
        lang: Optional[str] = None,
        prefer_auto: bool = False,
        output: Optional[str] = None,
    ) -> bool:
        url = resolve_url(url, self._prompter)
        if url is None:
            return False

        entries = self.list_subtitles(url)
        if entries is None:
            return False
        if not entries:
            print("No subtitles available for this video.")
            return False

        code, is_auto = self._pick(entries, lang, prefer_auto)
        location = self._locations.choose(output)

        options = {
            "skip_download": True,
            "writesubtitles": not is_auto,
            "writeautomaticsubtitles": is_auto,
            "subtitleslangs": [code],
            # 'best' lets yt-dlp pick the best subtitle format the site offers.
            "subtitlesformat": "best",
            "outtmpl": os.path.join(escape_template(location), "%(title)s.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
        }
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])
        except Exception as exc:  # noqa: BLE001
            print(f"Could not download subtitle: {exc}")
            return False
        print(f"Subtitle downloaded: {code} ({'auto-generated' if is_auto else 'manual'})")
        return True
