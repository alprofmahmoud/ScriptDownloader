"""Runs yt-dlp jobs and records their progress in the history."""

from __future__ import annotations

from typing import Any, Dict, Optional

import yt_dlp

from ..constants import Status
from ..history.status_manager import PlaylistContext, ProgressUpdate, StatusManager
from ..ui.colors import strip_ansi
from .models import DownloadJob


def classify_failure(message: str) -> str:
    """Map a yt-dlp error message to the history status it should be stored as."""
    if "Private video" in message:
        return Status.SKIPPED_PRIVATE
    if "Video unavailable" in message:
        return Status.SKIPPED_UNAVAILABLE
    return Status.ERROR


class _SilentLogger:
    """Swallows yt-dlp's own output during the pre-download probe, so a failure
    is reported once (by us) instead of twice."""

    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        pass


class ProgressRecorder:
    """yt-dlp progress hook that mirrors download state into the history.

    One recorder lives for exactly one job, so no state leaks between downloads.
    """

    def __init__(self, status: StatusManager, job: DownloadJob) -> None:
        self._status = status
        self._job = job
        self.finished = False
        self._video_id: Optional[str] = None

    def on_progress(self, event: Dict[str, Any]) -> None:
        state = event.get("status")
        if state not in ("downloading", "finished"):
            return
        info = event.get("info_dict") or {}
        if state == "finished":
            self.finished = True
            status, percent = Status.FINISHED, "100%"
        else:
            status = Status.DOWNLOADING
            percent = strip_ansi(event.get("_percent_str", "0%")).strip()
        if info.get("id"):
            self._video_id = info["id"]

        update = ProgressUpdate(
            status=status,
            location=self._job.location,
            percent=percent,
            format_id=info.get("format_id", "N/A"),
            title=info.get("title", "N/A"),
            video_id=self._video_id,
        )
        playlist_index = info.get("playlist_index")
        if playlist_index is None:
            self._status.update_status_by_url(self._job.url, update)
        else:
            self._status.update_status_by_url_playlist(
                playlist_url=self._job.url,
                video_url=info.get("webpage_url") or info.get("url"),
                update=update,
                playlist=PlaylistContext(
                    title=info.get("playlist_title"),
                    index=playlist_index,
                    count=info.get("n_entries"),
                    total_videos=self._job.playlist_total,
                    extras=self._job.entry_extras,
                ),
            )


class DownloadCore:
    def __init__(self, status: StatusManager) -> None:
        self._status = status

    # -------------------------------------------------------------------- probe
    def probe_video_info(self, url: str) -> Optional[Dict[str, Any]]:
        """Extract metadata without downloading.

        Used for the duplicate check and file-name collision handling, and the
        result is reused by :meth:`run` so the page is only parsed once. Returns
        ``None`` on failure — callers must then continue without probing.
        """
        probe_options = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "logger": _SilentLogger(),
        }
        try:
            with yt_dlp.YoutubeDL(probe_options) as ydl:
                return ydl.extract_info(url, download=False)
        except Exception as exc:  # noqa: BLE001
            # Some extractors append a long "please report this issue" paragraph.
            reason = str(exc).splitlines()[0].split("; please report")[0]
            print(f"Could not probe video info before download: {reason}")
            return None

    # ---------------------------------------------------------------------- run
    def run(self, job: DownloadJob) -> str:
        """Execute ``job`` and return its final :class:`Status` value."""
        recorder = ProgressRecorder(self._status, job) if job.track_history else None
        options = dict(job.options)
        if recorder:
            options["progress_hooks"] = [*options.get("progress_hooks", []), recorder.on_progress]

        outcome = Status.FINISHED
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                self._execute(ydl, job)
        except KeyboardInterrupt:
            print("\n⏹️ Download cancelled by user!")
            outcome = Status.CANCELLED
        except (yt_dlp.utils.DownloadError, yt_dlp.utils.ExtractorError) as exc:
            outcome = classify_failure(str(exc))
            label = "Skipping" if outcome != Status.ERROR else "Download error:"
            print(f"❗{label} {exc}")
        except Exception as exc:  # noqa: BLE001
            outcome = Status.ERROR
            print(f"Unexpected error: {exc}")
        else:
            if recorder and not recorder.finished:
                # yt-dlp runs with ignoreerrors, so a failed download does not raise.
                outcome = Status.ERROR
                print("❗Download did not complete.")

        if outcome == Status.FINISHED:
            if recorder:
                print(" ✅ Download completed!")
        else:
            self._record_failure(job, outcome)
        return outcome

    @staticmethod
    def _execute(ydl: "yt_dlp.YoutubeDL", job: DownloadJob) -> None:
        if job.preloaded_info is None:
            ydl.download([job.url])
            return
        try:
            # Reuse the info extracted by the probe instead of parsing the page again.
            ydl.process_ie_result(job.preloaded_info, download=True)
        except Exception:  # noqa: BLE001
            # Cached info goes stale (expired CDN links on e.g. TikTok/Instagram)
            # if time passed between the probe and the download; re-extract.
            print("Cached video info could not be reused, re-fetching before download...")
            ydl.download([job.url])

    def _record_failure(self, job: DownloadJob, outcome: str) -> None:
        # Playlist jobs already track per-video status; a standalone entry for the
        # playlist URL would only create a confusing duplicate.
        if not job.track_history or job.is_playlist:
            return
        self._status.update_status_by_url(
            job.url, ProgressUpdate(status=outcome, location=job.location)
        )
