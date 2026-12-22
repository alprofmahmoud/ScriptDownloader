"""Exceptions of the prepare feature."""

from ...errors import ScriptDownloaderError


class PrepareError(ScriptDownloaderError):
    """An expected failure for one video or for the whole run."""


class YouTubeError(PrepareError):
    """YouTube or yt-dlp could not give us what we asked for."""
