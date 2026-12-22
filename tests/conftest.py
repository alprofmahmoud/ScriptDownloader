"""Shared fixtures.

``yt_dlp`` and ``filelock`` are replaced by tiny stand-ins when they are not
installed, so the suite runs anywhere (including offline CI). When the real
packages are present they are used as-is; tests that need a downloader patch
``YoutubeDL`` themselves, so no test ever touches the network.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _install_stubs() -> None:
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        yt_dlp = types.ModuleType("yt_dlp")
        utils = types.ModuleType("yt_dlp.utils")
        postprocessor = types.ModuleType("yt_dlp.postprocessor")

        class DownloadError(Exception):
            pass

        class ExtractorError(Exception):
            pass

        class MetadataParserPP:
            @staticmethod
            def replacer(*args, **kwargs):  # pragma: no cover - never executed
                pass

        class YoutubeDL:
            def __init__(self, params=None):
                self.params = params or {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        utils.DownloadError, utils.ExtractorError = DownloadError, ExtractorError
        postprocessor.MetadataParserPP = MetadataParserPP
        yt_dlp.YoutubeDL, yt_dlp.utils, yt_dlp.postprocessor = YoutubeDL, utils, postprocessor
        sys.modules.update(
            {"yt_dlp": yt_dlp, "yt_dlp.utils": utils, "yt_dlp.postprocessor": postprocessor}
        )

    try:
        import filelock  # noqa: F401
    except ImportError:
        filelock = types.ModuleType("filelock")

        class FileLock:
            def __init__(self, path, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        filelock.FileLock = FileLock
        sys.modules["filelock"] = filelock


_install_stubs()

from scriptdownloader.cli.prompts import Prompter  # noqa: E402
from scriptdownloader.config import Settings  # noqa: E402


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        env_file=tmp_path / ".env_sdv",
        download_dir=tmp_path / "Downloads",
    )


@pytest.fixture
def quiet_prompter() -> Prompter:
    """Non-interactive: returns defaults, fails when a value is required."""
    return Prompter(interactive=False)


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else []

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class FakeSession:
    """Records requests; ``responses`` maps method -> FakeResponse (or an Exception to raise)."""

    def __init__(self, **responses):
        self.responses = responses
        self.calls = []

    def _handle(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        result = self.responses.get(method, FakeResponse())
        if isinstance(result, Exception):
            raise result
        return result

    def get(self, url, **kwargs):
        return self._handle("get", url, **kwargs)

    def post(self, url, **kwargs):
        return self._handle("post", url, **kwargs)

    def delete(self, url, **kwargs):
        return self._handle("delete", url, **kwargs)


@pytest.fixture
def fake_session():
    return FakeSession
