"""``sdv doctor``: verify the installation and explain how to fix what is wrong."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import shutil
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from .. import __version__
from ..config import Settings
from . import completion, setup
from .spec import spec_fingerprint

OK, WARN, FAIL = "ok", "warn", "fail"
SYMBOLS = {OK: "✔", WARN: "!", FAIL: "✘"}

REQUIRED_PACKAGES = (
    ("yt_dlp", "yt-dlp"),
    ("filelock", "filelock"),
    ("requests", "requests"),
    ("dotenv", "python-dotenv"),
)
MIN_PYTHON = (3, 9)


@dataclass
class Check:
    status: str
    name: str
    detail: str = ""
    hint: str = ""
    fix: Optional[Callable[[], str]] = None


# --------------------------------------------------------------------- checks
def check_python() -> Check:
    version = ".".join(map(str, sys.version_info[:3]))
    if sys.version_info[:2] >= MIN_PYTHON:
        return Check(OK, "Python", version)
    return Check(FAIL, "Python", f"{version} (need {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+)", "Install a newer Python.")


def _is_importable(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ValueError, ImportError):  # e.g. a module injected into sys.modules without a spec
        return module in sys.modules


def check_packages() -> List[Check]:
    results = []
    for module, dist in REQUIRED_PACKAGES:
        if not _is_importable(module):
            results.append(Check(FAIL, dist, "not installed", f"Run: pip install {dist}   (or ./install.sh)"))
            continue
        try:
            version = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            version = "installed"
        results.append(Check(OK, dist, version))
    return results


def check_ffmpeg() -> List[Check]:
    results = []
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if path:
            results.append(Check(OK, tool, path))
        else:
            results.append(
                Check(WARN, tool, "not found",
                      "Needed to merge video+audio. Termux: pkg install ffmpeg · Debian: apt install ffmpeg")
            )
    return results


def check_data_dir(settings: Settings) -> List[Check]:
    results = []
    try:
        settings.ensure_dirs()
        probe = settings.data_dir / ".write-test"
        probe.write_text("ok")
        probe.unlink()
        results.append(Check(OK, "Data folder", str(settings.data_dir)))
    except OSError as exc:
        results.append(Check(FAIL, "Data folder", f"{settings.data_dir}: {exc}", "Fix permissions or set SDV_DATA_DIR."))
        return results

    history = settings.history_file
    if not history.exists():
        results.append(Check(OK, "History file", "none yet (created on first download)"))
        return results
    try:
        entries = json.loads(history.read_text(encoding="utf-8"))
        if not isinstance(entries, list):
            raise ValueError("top level is not a list")
        results.append(Check(OK, "History file", f"{len(entries)} entries · {history}"))
    except (OSError, ValueError) as exc:
        results.append(
            Check(FAIL, "History file", f"unreadable: {exc}",
                  f"It will be moved aside automatically on next use; a backup may exist at {history}.bak")
        )
    return results


def check_download_dir(settings: Settings) -> Check:
    folder = settings.download_dir
    if folder.is_dir() and os.access(folder, os.W_OK):
        return Check(OK, "Download folder", str(folder))
    if not folder.exists():
        return Check(OK, "Download folder", f"{folder} (will be created on first download)")
    return Check(FAIL, "Download folder", f"{folder} is not writable", "Fix its permissions.")


def check_pager() -> Check:
    path = shutil.which("less")
    if path:
        return Check(OK, "Pager (less)", path)
    return Check(WARN, "Pager (less)", "not found", "Long history lists will print without paging. apt/pkg install less")


def check_cloud(settings: Settings, offline: bool) -> List[Check]:
    results = []
    env_file = settings.env_file
    if env_file.exists():
        mode = stat.S_IMODE(env_file.stat().st_mode)
        if mode & 0o077:
            def tighten() -> str:
                env_file.chmod(0o600)
                return f"chmod 600 {env_file}"

            results.append(
                Check(WARN, "Credentials file", f"{env_file} is readable by other users (mode {mode:o})",
                      f"Run: chmod 600 {env_file}", fix=tighten)
            )
        else:
            results.append(Check(OK, "Credentials file", str(env_file)))
    else:
        results.append(Check(WARN, "Credentials file", f"{env_file} not found", "Optional: see SUPABASE_SETUP.md for cloud sync."))

    if not settings.supabase_configured:
        results.append(Check(WARN, "Supabase", "not configured — history stays local", "Set SUPABASE_URL and SUPABASE_KEY (see .env.example)."))
        return results
    if offline:
        results.append(Check(OK, "Supabase", "configured (connection test skipped: --offline)"))
        return results

    try:
        from ..history.supabase import SupabaseClient

        client = SupabaseClient(settings.supabase_url, settings.supabase_key, settings.request_timeout, notify=lambda _m: None)
        ok, message = client.ping()
    except ImportError as exc:
        ok, message = False, f"cannot test ({exc})"
    results.append(Check(OK if ok else FAIL, "Supabase", message, "" if ok else "Re-check SUPABASE_URL / SUPABASE_KEY and the table."))
    return results


def check_launcher() -> Check:
    path = shutil.which("sdv")
    if path:
        return Check(OK, "`sdv` command", path)
    return Check(WARN, "`sdv` command", "not on PATH", "Run: sdv setup   (or ./install.sh)")


def check_completion(settings: Settings, shell: str, home: Path) -> Check:
    name = f"Tab completion ({shell})"
    stamped = setup.completion_status(shell, home)

    def reinstall() -> str:
        setup.install_completion([shell], settings, home)
        return f"reinstalled {shell} completion"

    if stamped is None:
        return Check(WARN, name, "not installed", "Run: sdv completion install", fix=reinstall)
    if stamped != spec_fingerprint():
        return Check(WARN, name, "installed but out of date", "Run: sdv completion install", fix=reinstall)
    rc = setup.rc_file(shell, home)
    if rc is not None and not setup.has_block(rc, "completion"):
        return Check(WARN, name, f"script present but {rc.name} does not load it",
                     "Run: sdv completion install", fix=reinstall)
    return Check(OK, name, "installed and up to date")


# ----------------------------------------------------------------------- run
def collect(settings: Settings, offline: bool, home: Path) -> List[Check]:
    checks: List[Check] = [check_python()]
    checks += check_packages()
    checks += check_ffmpeg()
    checks += check_data_dir(settings)
    checks.append(check_download_dir(settings))
    checks.append(check_pager())
    checks += check_cloud(settings, offline)
    checks.append(check_launcher())
    checks.append(check_completion(settings, setup.detect_shell(), home))
    return checks


def render(checks: List[Check]) -> None:
    for check in checks:
        detail = f" — {check.detail}" if check.detail else ""
        print(f"  {SYMBOLS[check.status]} {check.name}{detail}")
        if check.hint and check.status != OK:
            print(f"      → {check.hint}")


def run(args, settings: Settings) -> int:
    home = Path.home()
    print(f"sdv doctor — ScriptDownloader {__version__}\n")
    checks = collect(settings, args.offline, home)
    render(checks)

    if args.fix:
        fixable = [check for check in checks if check.fix and check.status != OK]
        if fixable:
            print("\nApplying fixes:")
            for check in fixable:
                print(f"  ✔ {check.fix()}")
            print("\nRe-checking:\n")
            checks = collect(settings, args.offline, home)
            render(checks)
        else:
            print("\nNothing to fix automatically.")

    failures = sum(check.status == FAIL for check in checks)
    warnings = sum(check.status == WARN for check in checks)
    print(f"\n{len(checks) - failures - warnings} ok · {warnings} warning(s) · {failures} problem(s)")
    if (warnings or failures) and not args.fix and any(c.fix for c in checks if c.status != OK):
        print("Tip: `sdv doctor --fix` repairs permissions and tab completion for you.")
    return 1 if failures else 0
