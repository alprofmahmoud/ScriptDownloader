"""Download every URL listed in a queue file, one after another."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from ..constants import Status
from ..history.query_manager import QueryManager
from ..ui.display import DisplayQuery
from ..ui.status_box import show_history_box
from ..utils.validators import is_valid_url_format
from .choices import ChoiceResolver
from .core import DownloadCore
from .models import DownloadChoices, DownloadJob, DownloadPreferences
from .options import build_ydl_options


class PendingUrlQueue:
    """A text file with one URL per line. URLs are *consumed*: popping removes the line."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def _read(self) -> List[str]:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            print(f"Not found {self._path}")
            return []
        except OSError as exc:
            print(f"Error: {exc}")
            return []
        return [line.strip() for line in lines if line.strip()]

    def count(self) -> int:
        return len(self._read())

    def peek(self) -> Optional[str]:
        urls = self._read()
        return urls[0] if urls else None

    def pop(self) -> Tuple[Optional[str], int]:
        """Remove and return the first URL, plus how many were queued *before* removing it."""
        urls = self._read()
        if not urls:
            return None, 0
        # Write to a temp file and swap, so a crash cannot truncate the queue.
        tmp = self._path.with_name(self._path.name + ".tmp")
        tmp.write_text("".join(f"{line}\n" for line in urls[1:]), encoding="utf-8")
        tmp.replace(self._path)
        return urls[0], len(urls)


class BatchDownloader:
    def __init__(
        self,
        core: DownloadCore,
        resolver: ChoiceResolver,
        queries: QueryManager,
        display: DisplayQuery,
    ) -> None:
        self._core = core
        self._resolver = resolver
        self._queries = queries
        self._display = display

    def run(
        self,
        queue_file: Path,
        preferences: DownloadPreferences = DownloadPreferences(),
        *,
        ask_each: bool = False,
        list_formats: bool = False,
    ) -> bool:
        """Work through the queue.

        By default quality and folder are resolved once and reused. With
        ``ask_each`` they are resolved again for every URL; ``list_formats``
        prints the available formats before each download.
        """
        queue = PendingUrlQueue(queue_file)
        if queue.peek() is None:
            print("No URLs found in file!")
            return False

        shared: Optional[DownloadChoices] = None if ask_each else self._resolver.resolve(preferences)

        url, total = queue.pop()
        print(f"Total urls remaining: {total}")
        all_ok = True
        while url is not None:
            if not is_valid_url_format(url):
                print(f"❌ Skipping invalid URL: {url}")
                all_ok = False
            else:
                outcome = self._download_one(url, total, preferences, shared, list_formats)
                if outcome == Status.CANCELLED:
                    return False  # Ctrl+C means "stop", not "skip to the next one"
                all_ok = all_ok and outcome == Status.FINISHED
            url, total = queue.pop()
            print(f"Total urls remaining: {total}")
        return all_ok

    def _download_one(
        self,
        url: str,
        total: int,
        preferences: DownloadPreferences,
        shared: Optional[DownloadChoices],
        list_formats: bool,
    ) -> str:
        show_history_box(self._queries, self._display, url, kind="batch", total_urls=total)

        if list_formats:
            self._core.run(
                DownloadJob(url=url, options={"listformats": True, "quiet": True, "skip_download": True},
                            track_history=False)
            )

        choices = shared or self._resolver.resolve(preferences)
        options = build_ydl_options(
            choices,
            embed_thumbnail=preferences.embed_thumbnail,
            user_agent=preferences.user_agent,
        )
        return self._core.run(DownloadJob(url=url, options=options, location=choices.location))
