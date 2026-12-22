#!/usr/bin/env python3
"""Backwards-compatible entry point: ``python main_sd.py`` behaves like ``sdv``.

Prefer the installed ``sdv`` command (see ./install.sh).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from scriptdownloader.cli.main import main
except ImportError as exc:  # a dependency is missing
    sys.exit(f"Missing dependency: {exc}\nInstall everything with ./install.sh (or: pip install -r requirements.txt)")

if __name__ == "__main__":
    sys.exit(main())
