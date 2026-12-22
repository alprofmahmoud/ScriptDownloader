"""Exception hierarchy.

Everything derived from :class:`ScriptDownloaderError` carries a message that is
safe to show to the user as-is; the CLI prints it without a traceback.
"""


class ScriptDownloaderError(Exception):
    """Base class for expected, user-facing errors."""


class InputError(ScriptDownloaderError):
    """The user supplied something invalid (bad URL, bad number, missing value)."""


class HistoryError(ScriptDownloaderError):
    """The history file exists but could not be read, so it must not be rewritten."""


class UserCancelled(ScriptDownloaderError):
    """The user aborted an interactive prompt (Ctrl+D / end of input)."""
