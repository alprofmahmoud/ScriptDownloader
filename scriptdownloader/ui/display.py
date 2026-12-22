"""Terminal rendering of history information: status boxes and the downloads table."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from ..utils.locations import shorten_path_for_display
from .colors import Color, colorize, visible_length
from .pager import page_text

URL_COLUMN_MAX = 25
LOCATION_PREVIEW_WIDTH = 14


def truncate_tail(text: object, max_length: int) -> str:
    """Keep the *end* of a path: ``/very/long/folder`` -> ``...ng/folder``."""
    text = str(text)
    if len(text) <= max_length:
        return text
    if max_length < 4:
        return text[:max_length]
    return "..." + text[-(max_length - 3):]


def truncate_url(url: object, max_length: int) -> str:
    """Drop the scheme (and ``www.``), then truncate: the host and path are what matter."""
    text = str(url)
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    if text.startswith("www."):
        text = text[4:]
    if len(text) <= max_length:
        return text
    if max_length < 4:
        return text[:max_length]
    return text[: max_length - 3] + "..."


@dataclass(frozen=True)
class _Column:
    header: str
    width: int
    align: str  # "^" centred, "<" left


class DisplayQuery:
    def __init__(self, width: int = 40) -> None:
        self.width = width

    # ------------------------------------------------------------- status boxes
    def _print_box(self, id_value: object, content: str, width: Optional[int] = None) -> None:
        """Print a one-row box: ``| <id> | <content> |`` between two rules."""
        width = width or self.width
        id_text = str(id_value)
        rule = f"+{'-' * (len(id_text) + 2)}+{'-' * width}+"
        padding = max(width - visible_length(content) - 2, 0)
        row = f"| {colorize(id_text, Color.BLUE)} | {content}{' ' * padding} |"
        print(rule)
        print(row)
        print(rule)

    def show_single(self, query_result: Dict[str, Any]) -> None:
        location = shorten_path_for_display(query_result.get("location")) or "N/A"
        self._print_box(query_result.get("id", "N/A"), f"Found in 📁 {location}")

    def show_from_file(self, query_result: Dict[str, Any], total_urls: Optional[int]) -> None:
        location = shorten_path_for_display(query_result.get("location")) or "N/A"
        total = f" (Total: {colorize(total_urls, Color.GREEN)} URLs)"
        self._print_box(query_result.get("id", "N/A"), f"Found in 📁 {location}{total}")

    def show_playlist(self, query_result: Dict[str, Any]) -> None:
        title = query_result.get("playlist_title") or "N/A"
        location = truncate_tail(query_result.get("location") or "not chosen yet", LOCATION_PREVIEW_WIDTH)
        done = colorize(query_result.get("downloaded_count", 0), Color.CYAN)
        total = colorize(query_result.get("total_videos") or "N/A", Color.GREEN)
        content = f"Found in 📁 {location} — {title}: {done} of {total} downloaded"
        self._print_box(query_result.get("id", "N/A"), content, width=50)

    def show_not_found(self, new_id: object = None, total_urls: Optional[int] = None) -> None:
        content = "Not found"
        if total_urls is not None:
            content += f" (Total: {colorize(total_urls, Color.GREEN)} URLs)"
        self._print_box("-" if new_id is None else new_id, content)

    # ------------------------------------------------------------ downloads table
    def show_downloads_table(self, query_result: Dict[str, Any]) -> None:
        lines = self._build_downloads_table_lines(query_result)
        if lines is None:
            print("No downloads found with the specified status.")
            return
        for line in lines:
            print(line)

    def page_downloads_table(self, query_result: Dict[str, Any], title: Optional[str] = None) -> None:
        """Same table as :meth:`show_downloads_table`, through a ``less``-style pager."""
        lines = self._build_downloads_table_lines(query_result)
        if lines is None:
            print("No downloads found with the specified status.")
            return
        blocks = [colorize(title, Color.BOLD) + "\n"] if title else []
        blocks.append("\n".join(lines))
        page_text("\n".join(blocks))

    def _build_downloads_table_lines(self, query_result: Dict[str, Any]) -> Optional[List[str]]:
        entries: Sequence[Dict[str, Any]] = query_result.get("entries", [])
        if not entries:
            return None
        has_playlist = query_result.get("has_playlist", False)

        rows = [self._table_row(item, has_playlist) for item in entries]
        columns = self._table_columns(rows, has_playlist)

        def render(cells: Sequence[str]) -> str:
            body = " | ".join(f"{cell:{col.align}{col.width}}" for cell, col in zip(cells, columns))
            return f"| {body} |"

        rule = "+" + "+".join("-" * (col.width + 2) for col in columns) + "+"
        lines = [rule, render([col.header for col in columns]), rule]
        lines += [render(row) for row in rows]
        lines.append(rule)
        return lines

    @staticmethod
    def _table_row(item: Dict[str, Any], has_playlist: bool) -> List[str]:
        url = truncate_url(item.get("url") or item.get("playlist_url") or "N/A", URL_COLUMN_MAX)
        cells = [str(item.get("id", "N/A")), url, str(item.get("status", "N/A"))]

        if "playlist_count" in item:  # a playlist entry: progress = videos finished / total
            done = item.get("downloaded_count", 0)
            total = item.get("total_videos") or item.get("playlist_count") or "N/A"
            if isinstance(total, (int, float)) and total > 0:
                percent = f"{done / total * 100:.1f}%"
            else:
                percent = "N/A"
            return cells + [percent, str(done), str(total)]

        cells.append(str(item.get("percent_str") or "N/A"))
        return cells + ["-", "-"] if has_playlist else cells

    @staticmethod
    def _table_columns(rows: Sequence[Sequence[str]], has_playlist: bool) -> List[_Column]:
        def widest(index: int, minimum: int) -> int:
            return max([minimum] + [len(row[index]) for row in rows])

        columns = [
            _Column("ID", widest(0, 2), "^"),
            _Column("URL", min(widest(1, 3), URL_COLUMN_MAX), "<"),
            _Column("Status", widest(2, 6), "<"),
            _Column("Progress", widest(3, 8), "^"),
        ]
        if has_playlist:
            columns += [_Column("Done", widest(4, 8), "^"), _Column("Total", widest(5, 8), "^")]
        return columns
