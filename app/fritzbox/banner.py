#!/usr/bin/env python3
#
# app/fritzbox/banner.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Startup banner for fritzfluxdb, rendered by the shared logging package."""

from __future__ import annotations

import sys
import threading
from contextlib import suppress

import gillbates_github_release_checker as release_checker
import gillbates_logging

_LOGO = r"""
  __      _ _        __ _               _ _
 / _|_ __(_) |_ ____/ _| |_   ___  ____| | |__
| |_| '__| | __|_  / |_| | | | \ \/ / _` | '_ \
|  _| |  | | |_ / /|  _| | |_| |>  < (_| | |_) |
|_| |_|  |_|\__/___|_| |_|\__,_/_/\_\__,_|_.__/
"""


TAGLINE = "Lightweight metrics collector for your FRITZ!Box"
# A hanging name lookup must not delay the daemon start.
_NOTICE_DEADLINE = 5.0


def _release_notice(version: str, repo: str, use_color: bool) -> str | None:
    """Return the newer-release line of the latest GitHub release, or None when current or unknown."""
    status = release_checker.release_status(version, repo)
    return status.notice(use_color=use_color) if status.state is release_checker.ReleaseState.NEWER else None


def _print_release_notice(version: str, repo: str, use_color: bool) -> None:
    box: list[str] = []

    def lookup() -> None:
        with suppress(Exception):
            if notice := _release_notice(version, repo, use_color):
                box.append(notice)

    worker = threading.Thread(target=lookup, name="release-notice", daemon=True)
    worker.start()
    worker.join(_NOTICE_DEADLINE)
    if box and not worker.is_alive():
        sys.stdout.write(box[0] + "\n\n")
        sys.stdout.flush()


def print_banner() -> None:
    """Print the fritzfluxdb startup banner and the notice for a newer release to stdout.

    Version, git sha and build date come from BUILD_INFO (via app.utils.version).
    Never raises: a cosmetic banner must not be able to take the daemon down.
    """
    try:
        from app.utils.version import (
            AUTHOR,
            GIT_SHA,
            REPO_SLUG,
            URL,
            VERSION,
            VERSION_DATE,
        )

        version_line = f"v{VERSION}"
        if GIT_SHA:
            version_line += f" ({GIT_SHA[:7]})"
        if VERSION_DATE:
            version_line += f" | built {VERSION_DATE}"
        gillbates_logging.print_banner(_LOGO, TAGLINE, [version_line, f"(C) 2026 {AUTHOR} - {URL}"])
        _print_release_notice(VERSION, REPO_SLUG, gillbates_logging.supports_color(sys.stdout))
    except Exception:  # noqa: BLE001, S110 - a cosmetic banner must never take the daemon down
        pass
