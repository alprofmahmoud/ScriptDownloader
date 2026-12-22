"""Text cleaning and the **naming rules** for the files `sdv prepare` creates.

The defaults reproduce the study-assistant convention::

    folder / note name:   <course>-Lec<NN>-<title>        (title lowercase, hyphen-joined)
    chunk files:          chunk01.txt, chunk02.txt, ...
    folder layout:        <course>/<playlist>/_chunks/<note name>/

Every part of that is a *rule* the user can change (:class:`NamingRules`): the three
templates, the word separator, the letter case, whether a leading "Lecture 3:" is removed
and how long a title may get. Rules are validated when they are created, so a typo in a
template fails immediately with a clear message instead of producing odd folders.

Generated names never contain invisible Unicode characters or path separators.
"""

from __future__ import annotations

import re
import string
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Mapping

from ...utils.filenames import INVALID_FILENAME_CHARS, strip_invalid_chars

INVISIBLE_CHARS = re.compile("[\u2066-\u2069\u200e\u200f\u202a-\u202e\ufeff]")
_WHITESPACE = re.compile(r"\s+")
_LECTURE_PREFIX = re.compile(r"^lecture\s*\d+\s*[:.\-\u2013\u2014]\s*", re.IGNORECASE)
_NOT_WORD = re.compile(r"[^\w\s-]")
_WORD_BREAKS = re.compile(r"[\s-]+")
_COURSE_ID = re.compile(r"^[\w .\-]+$")
_LAYER_PREFIX = re.compile(r"^L\d+")

CASE_LOWER = "lower"
CASE_KEEP = "keep"
CASES: Dict[str, str] = {
    CASE_LOWER: "Lowercase the title (default)",
    CASE_KEEP: "Keep the title's capitalisation",
}

PREFIX_STRIP = "strip"
PREFIX_KEEP = "keep"
PREFIXES: Dict[str, str] = {
    PREFIX_STRIP: "Remove a leading 'Lecture 3:' from the title (default)",
    PREFIX_KEEP: "Keep it",
}

# Placeholders each template may use.
VIDEO_FIELDS: FrozenSet[str] = frozenset({"course", "no", "title", "playlist"})
LAYOUT_FIELDS: FrozenSet[str] = frozenset({"course", "playlist"})
CHUNK_FIELDS: FrozenSet[str] = frozenset({"n"})

DEFAULT_VIDEO_TEMPLATE = "{course}-Lec{no:02d}-{title}"
DEFAULT_LAYOUT_TEMPLATE = "{course}/{playlist}/_chunks"
DEFAULT_CHUNK_TEMPLATE = "chunk{n:02d}"
MAX_TITLE_LENGTH = 120


# ------------------------------------------------------------------ text helpers
def clean_text(text: str) -> str:
    """Remove invisible characters and collapse all whitespace to single spaces."""
    return _WHITESPACE.sub(" ", INVISIBLE_CHARS.sub("", text)).strip()


def strip_lecture_prefix(title: str) -> str:
    """'Lecture 1: Intro' -> 'Intro'."""
    return _LECTURE_PREFIX.sub("", title)


def safe_segment(text: str) -> str:
    """Make ``text`` usable as ONE path component (no separators, no '.'/'..', not empty)."""
    cleaned = strip_invalid_chars(clean_text(text)).strip(" .")
    return cleaned or "untitled"


def validate_course_id(course_id: str) -> None:
    """Allowed: letters, digits, spaces, periods, underscores, hyphens."""
    if not _COURSE_ID.match(course_id):
        raise ValueError("course-id may only contain letters, digits, spaces, periods, underscores, hyphens")


def has_layer_prefix(course_id: str) -> bool:
    """The note frontmatter takes `layer` from the L-number prefix, e.g. L3."""
    return bool(_LAYER_PREFIX.match(course_id))


def make_labels_unique(labels: List[str]) -> List[str]:
    """Keep progress checkboxes unambiguous: 'A', 'A' -> 'A', 'A - 2'."""
    seen: Dict[str, int] = {}
    result = []
    for label in labels:
        seen[label] = seen.get(label, 0) + 1
        result.append(label if seen[label] == 1 else f"{label} - {seen[label]}")
    return result


def _template_fields(template: str) -> List[str]:
    try:
        return [name for _lit, name, _spec, _conv in string.Formatter().parse(template) if name is not None]
    except ValueError as exc:
        raise ValueError(f"invalid template {template!r}: {exc}") from exc


def _check_template(label: str, template: str, allowed: FrozenSet[str], required: FrozenSet[str], sample: Mapping[str, Any]) -> None:
    names = _template_fields(template)
    unknown = sorted(set(names) - allowed)
    if unknown:
        raise ValueError(
            f"{label}: unknown placeholder {{{unknown[0]}}} — you can use: "
            + ", ".join("{" + name + "}" for name in sorted(allowed))
        )
    absent = sorted(required - set(names))
    if absent:
        raise ValueError(f"{label}: must contain {{{absent[0]}}} so names stay unique")
    try:
        template.format(**sample)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"{label}: cannot be filled in ({exc}); example: {DEFAULT_VIDEO_TEMPLATE}") from exc


# ------------------------------------------------------------------------ rules
@dataclass(frozen=True)
class NamingRules:
    """How `sdv prepare` names its folders and files. See the module docstring."""

    video: str = DEFAULT_VIDEO_TEMPLATE
    layout: str = DEFAULT_LAYOUT_TEMPLATE
    chunk: str = DEFAULT_CHUNK_TEMPLATE
    separator: str = "-"
    case: str = CASE_LOWER
    lecture_prefix: str = PREFIX_STRIP
    max_title_length: int = MAX_TITLE_LENGTH

    def __post_init__(self) -> None:
        _check_template(
            "name template", self.video, VIDEO_FIELDS, frozenset({"no"}),
            {"course": "C", "no": 1, "title": "t", "playlist": "p"},
        )
        _check_template("layout", self.layout, LAYOUT_FIELDS, frozenset(), {"course": "C", "playlist": "p"})
        if not set(_template_fields(self.layout)):
            raise ValueError("layout: must contain {course} or {playlist} so different courses stay apart")
        _check_template("chunk name", self.chunk, CHUNK_FIELDS, CHUNK_FIELDS, {"n": 1})
        if self.layout.startswith(("/", "\\")) or ".." in self.layout.replace("\\", "/").split("/"):
            raise ValueError("layout: must be a relative path without '..'")
        if self.case not in CASES:
            raise ValueError(f"case: choose one of {', '.join(CASES)}")
        if self.lecture_prefix not in PREFIXES:
            raise ValueError(f"lecture-prefix: choose one of {', '.join(PREFIXES)}")
        if len(self.separator) != 1 or self.separator.isalnum() or INVALID_FILENAME_CHARS.match(self.separator):
            raise ValueError("separator: must be ONE character that is not a letter, digit or path character, e.g. - or _")
        if self.max_title_length < 10:
            raise ValueError("max-title-length: must be at least 10")

    # ---- title / slug
    def slug(self, text: str) -> str:
        """Title -> file-name-friendly words joined by the separator."""
        text = clean_text(text)
        if self.lecture_prefix == PREFIX_STRIP:
            text = strip_lecture_prefix(text)
        if self.case == CASE_LOWER:
            text = text.lower()
        words = [word for word in _WORD_BREAKS.split(_NOT_WORD.sub("", text)) if word]
        slug = self.separator.join(words)[: self.max_title_length].rstrip(self.separator)
        return slug or "untitled"

    # ---- rendered names
    def video_stem(self, course: str, no: int, title: str, playlist: str) -> str:
        """Folder name of one video (also the name used for its note and progress file)."""
        return safe_segment(self.video.format(course=course, no=no, title=self.slug(title), playlist=playlist))

    def layout_path(self, course: str, playlist: str) -> Path:
        """Relative folder (under the chosen download folder) that holds the video folders."""
        parts = [part for part in self.layout.replace("\\", "/").split("/") if part]
        return Path(*(safe_segment(part.format(course=course, playlist=playlist)) for part in parts))

    def chunk_file(self, number: int) -> str:
        return safe_segment(self.chunk.format(n=number)) + ".txt"

    # ---- persistence / display
    def updated(self, **changes: Any) -> "NamingRules":
        """A copy with the given fields replaced; ``None`` values are ignored ("not given")."""
        return replace(self, **{key: value for key, value in changes.items() if value is not None})

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "NamingRules":
        known = {f.name for f in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in known})

    def example(self, course: str = "L3-Missing", playlist_title: str = "The Missing Semester") -> str:
        """A readable preview, used by ``--show-rules``."""
        playlist = self.slug(playlist_title)
        folder = self.layout_path(course, playlist)
        stem = self.video_stem(course, 1, "Lecture 1: Course Overview + Introduction to the Shell", playlist)
        return f"{folder}/{stem}/{self.chunk_file(1)}"

    def describe(self) -> str:
        """The rules as aligned text, for ``--show-rules``."""
        rows = (
            ("name template", self.video),
            ("layout", self.layout),
            ("chunk name", self.chunk),
            ("separator", self.separator),
            ("case", f"{self.case}  ({CASES[self.case]})"),
            ("lecture prefix", f"{self.lecture_prefix}  ({PREFIXES[self.lecture_prefix]})"),
            ("max title length", str(self.max_title_length)),
        )
        width = max(len(label) for label, _value in rows)
        lines = [f"  {label:<{width}}  {value}" for label, value in rows]
        return "\n".join(lines + ["", f"  example: {self.example()}"])
