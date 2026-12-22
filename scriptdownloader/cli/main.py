"""Entry point of the ``sdv`` command."""

from __future__ import annotations

import os
import sys
import traceback
from typing import Optional, Sequence

from ..config import Settings
from ..errors import ScriptDownloaderError, UserCancelled
from .parser import build_parser


def _dispatch(args, settings: Settings) -> int:
    """Light commands are imported on their own so they work even when a heavy
    dependency (yt-dlp, requests) is missing — which is exactly when you need ``sdv doctor``."""
    command = args.command
    if command == "doctor":
        from . import doctor

        return doctor.run(args, settings)
    if command == "setup":
        from . import setup

        return setup.run_setup(args, settings)
    if command == "completion":
        from . import setup

        return setup.run_completion(args, settings)
    if command == "__complete":
        from . import setup

        return setup.run_complete(args, settings)

    from . import handlers

    return handlers.run(args, settings)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    for name in ("offline", "yes", "debug"):  # group commands (e.g. bare `sdv history`) have no common flags
        setattr(args, name, getattr(args, name, False))

    debug = args.debug or bool(os.environ.get("SDV_DEBUG"))
    try:
        return _dispatch(args, Settings.load())
    except KeyboardInterrupt:
        print("\nInterrupted by user (Ctrl+C).")
        return 130
    except UserCancelled as exc:
        print(f"\n{exc}")
        return 130
    except ScriptDownloaderError as exc:
        print(f"❌ {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001
        if debug:
            traceback.print_exc()
        else:
            print(f"❌ Unexpected error: {exc}\n   Re-run with --debug (or SDV_DEBUG=1) for the full traceback.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
