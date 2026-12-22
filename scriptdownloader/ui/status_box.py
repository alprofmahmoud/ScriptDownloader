"""The small box shown before a download: "have I seen this URL before?"."""

from __future__ import annotations

from typing import Optional

from ..history.query_manager import QueryManager
from .display import DisplayQuery


def show_history_box(
    queries: QueryManager,
    display: DisplayQuery,
    url: str,
    *,
    kind: str = "single",
    total_urls: Optional[int] = None,
    live_title: Optional[str] = None,
    live_total: Optional[int] = None,
) -> None:
    """Print what the history knows about ``url``.

    ``kind`` is ``"single"``, ``"batch"`` (shows the queue size) or
    ``"playlist"`` (``live_title``/``live_total`` override stale stored values).
    """
    result = queries.query_by_url(url)
    if result is None:
        display.show_not_found(queries.next_id(), total_urls)
    elif kind == "batch":
        display.show_from_file(result, total_urls)
    elif kind == "playlist":
        if live_total is not None:
            result["total_videos"] = live_total
        if live_title:
            result["playlist_title"] = live_title
        display.show_playlist(result)
    else:
        display.show_single(result)
