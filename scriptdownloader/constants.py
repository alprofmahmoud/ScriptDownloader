"""Shared constants.

``Status`` values are persisted in the history file and in Supabase, so they
must never be renamed.
"""


class Status:
    """Lifecycle states of a download as stored in the history."""

    QUEUED = "queued"
    DOWNLOADING = "downloading"
    FINISHED = "finished"
    ERROR = "error"
    CANCELLED = "cancelled"
    SKIPPED_PRIVATE = "skipped_private"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"

    #: What the tool calls an "incomplete" download.
    INCOMPLETE = (ERROR, DOWNLOADING)


#: ``entry_type`` of the summary entry written for a whole-channel download.
CHANNEL_ENTRY_TYPE = "channel"

MOBILE_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.6099.43 Mobile Safari/537.36"
)

URL_SCHEMES = ("http://", "https://")
