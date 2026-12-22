"""Values shared by the channel feature's command line and its downloader (no heavy imports)."""

DUPLICATES_ASK = "ask"
DUPLICATES_SKIP = "skip"
DUPLICATES_DOWNLOAD = "download"

DUPLICATE_MODES = {
    DUPLICATES_ASK: "Ask for every video that was already downloaded (default)",
    DUPLICATES_SKIP: "Skip videos that were already downloaded",
    DUPLICATES_DOWNLOAD: "Download them again",
}
