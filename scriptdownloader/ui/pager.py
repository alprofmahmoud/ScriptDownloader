"""Display long text through the system ``less`` when there is one."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys


def page_text(text: str) -> None:
    """Show ``text`` through ``less`` (like ``cmd | less``); print it plainly otherwise.

    ``-R`` keeps ANSI colours, ``-X`` leaves the table on screen after quitting,
    ``-F`` exits immediately when everything fits on one screen.
    """
    if not text:
        print("No data to display.")
        return

    less_path = shutil.which("less")
    if not less_path or not sys.stdout.isatty():
        print(text)
        return

    env = os.environ.copy()
    env.setdefault("LESS", "-R")
    try:
        subprocess.run([less_path, "-R", "-X", "-F"], input=text.encode("utf-8"), env=env, check=False)
    except OSError as exc:
        print(f"⚠️ Couldn't open pager ({exc}), printing instead:\n")
        print(text)
