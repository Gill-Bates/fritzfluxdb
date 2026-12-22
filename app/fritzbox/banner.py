#!/usr/bin/env python3
#
# app/fritzbox/banner.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Startup banner for fritzfluxdb, rendered by the shared logging package."""

from __future__ import annotations

import gillbates_logging

from app.utils.version import AUTHOR, GIT_SHA, REPO_SLUG, URL, VERSION, VERSION_DATE

_LOGO = r"""
  __      _ _        __ _               _ _
 / _|_ __(_) |_ ____/ _| |_   ___  ____| | |__
| |_| '__| | __|_  / |_| | | | \ \/ / _` | '_ \
|  _| |  | | |_ / /|  _| | |_| |>  < (_| | |_) |
|_| |_|  |_|\__/___|_| |_|\__,_/_/\_\__,_|_.__/
"""


TAGLINE = "Lightweight metrics collector for your FRITZ!Box"


def print_banner() -> None:
    """Print the fritzfluxdb startup banner and the notice for a newer release to stdout.

    Version, git sha and build date come from BUILD_INFO (via app.utils.version).
    An unwritable stdout is ignored: a cosmetic banner must not take the daemon down.
    """
    notes = [f"built {VERSION_DATE}"] if VERSION_DATE else []
    notes.append(f"(C) 2026 {AUTHOR} - {URL}")
    try:
        gillbates_logging.print_app_banner(
            _LOGO, TAGLINE, version=VERSION, git_sha=GIT_SHA, notes=notes, release_repo=REPO_SLUG
        )
    except (OSError, ValueError):
        pass
