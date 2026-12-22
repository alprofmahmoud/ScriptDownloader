"""Application settings and on-disk layout.

Nothing here touches the filesystem or the network at import time. Build a
:class:`Settings` with :meth:`Settings.load` and call :meth:`Settings.ensure_dirs`
when you actually need the directories.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping, Optional

DATA_DIR_ENV_VAR = "SDV_DATA_DIR"
ENV_FILE_NAME = ".env_sdv"

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def default_data_dir(environ: Mapping[str, str]) -> Path:
    """Where history, saved locations and the pending-URL queue live.

    Resolution order:
    1. ``$SDV_DATA_DIR`` when set.
    2. ``<checkout>/data`` when running from a source checkout (this is where
       the original script kept its data, so existing history keeps working).
    3. ``$XDG_DATA_HOME/scriptdownloader`` (default ``~/.local/share/...``).
    """
    override = environ.get(DATA_DIR_ENV_VAR)
    if override:
        return Path(override).expanduser()
    if (_PROJECT_ROOT / "pyproject.toml").is_file():
        return _PROJECT_ROOT / "data"
    base = environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "scriptdownloader"


def _read_env_file(path: Path) -> Dict[str, str]:
    """Return the non-empty values of a dotenv file, or ``{}`` if unreadable."""
    if not path.is_file():
        return {}
    try:
        from dotenv import dotenv_values
    except ImportError:
        return {}
    return {key: value for key, value in dotenv_values(path).items() if value}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    env_file: Path
    download_dir: Path
    supabase_url: str = ""
    supabase_key: str = ""
    # Kept short on purpose: pushes run inside the download progress hook, and
    # Python cannot interrupt a blocking network call, so a long timeout makes
    # Ctrl+C feel stuck on a slow connection.
    request_timeout: float = 4.0
    progress_throttle_seconds: float = 1.5
    max_saved_locations: int = 12

    @property
    def history_file(self) -> Path:
        return self.data_dir / "download_history.json"

    @property
    def locations_file(self) -> Path:
        return self.data_dir / "locations.txt"

    @property
    def pending_urls_file(self) -> Path:
        return self.data_dir / "pending_urls.txt"

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def load(
        cls,
        environ: Optional[Mapping[str, str]] = None,
        home: Optional[Path] = None,
    ) -> "Settings":
        """Read settings from ``~/.env_sdv`` first, then the process environment.

        The dotenv file wins over already-exported variables on purpose: a stale
        global ``.env`` exported by the shell must not override the values the
        user put in this tool's own file.
        """
        environ = os.environ if environ is None else environ
        home = home or Path.home()
        env_file = home / ENV_FILE_NAME
        file_values = _read_env_file(env_file)

        def pick(name: str) -> str:
            return (file_values.get(name) or environ.get(name) or "").strip()

        return cls(
            data_dir=default_data_dir(environ),
            env_file=env_file,
            download_dir=home / "Downloads",
            supabase_url=pick("SUPABASE_URL").rstrip("/"),
            supabase_key=pick("SUPABASE_KEY"),
        )
