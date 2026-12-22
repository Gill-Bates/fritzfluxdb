#!/usr/bin/env python3
#
# tests/test_version_build_info.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

from pathlib import Path

from app.fritzbox import banner
from app.fritzbox.banner import print_banner
from app.utils import version


def write_build_info(directory: Path, sha: str = "abc123") -> Path:
    path = directory / "BUILD_INFO"
    path.write_text(f"GIT_SHA={sha}\nBUILD_DATE=2026-09-28T14:36:39Z\n", encoding="utf-8")
    return path


def test_explicit_path_is_parsed(tmp_path):
    info = version.read_build_info(write_build_info(tmp_path))

    assert info == {"GIT_SHA": "abc123", "BUILD_DATE": "2026-09-28T14:36:39Z"}


def test_app_home_is_used_when_the_package_lives_elsewhere(tmp_path, monkeypatch):
    # Mirrors the container layout: the package is installed into site-packages, so
    # BUILD_INFO is not next to it and only APP_HOME points at the project root.
    site_packages = tmp_path / "site-packages"
    (site_packages / "app").mkdir(parents=True)
    app_home = tmp_path / "app"
    app_home.mkdir()
    write_build_info(app_home, sha="deadbeef")
    monkeypatch.setattr(version, "_PROJECT_ROOT", site_packages)
    monkeypatch.setenv("APP_HOME", str(app_home))

    assert version.read_build_info()["GIT_SHA"] == "deadbeef"


def test_missing_build_info_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(version, "_PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("APP_HOME", raising=False)

    assert version.read_build_info() == {}


def test_project_version_comes_from_pyproject(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "9.8.7"\n', encoding="utf-8")
    monkeypatch.setattr(version, "_PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("APP_HOME", raising=False)
    monkeypatch.setattr("importlib.metadata.version", lambda _: "installed-version")

    assert version.read_project_version() == "9.8.7"


def test_project_version_falls_back_to_installed_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(version, "_PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("APP_HOME", raising=False)
    monkeypatch.setattr("importlib.metadata.version", lambda _: "installed-version")

    assert version.read_project_version() == "installed-version"


def test_project_version_uses_app_home_for_container_layout(tmp_path, monkeypatch):
    app_home = tmp_path / "app"
    app_home.mkdir()
    (app_home / "pyproject.toml").write_text('[project]\nversion = "4.3.2"\n', encoding="utf-8")
    monkeypatch.setattr(version, "_PROJECT_ROOT", tmp_path / "site-packages")
    monkeypatch.setenv("APP_HOME", str(app_home))
    monkeypatch.setattr("importlib.metadata.version", lambda _: "installed-version")

    assert version.read_project_version() == "4.3.2"


def test_startup_banner_shows_tagline_version_build_date_and_copyright(capsys, monkeypatch):
    from gillbates_github_release_checker import ReleaseState, ReleaseStatus
    monkeypatch.setattr(
        "gillbates_github_release_checker.release_status",
        lambda running, repo, **_: ReleaseStatus(ReleaseState.CURRENT, repo, running, running),
    )
    monkeypatch.setattr(banner, "GIT_SHA", "bf62099abcdef")
    monkeypatch.setattr(banner, "VERSION_DATE", "2026-12-21")
    print_banner()
    lines = [line.strip() for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert lines[-4:] == [
        "Lightweight metrics collector for your FRITZ!Box",
        f"v{version.VERSION} (bf62099) | by {version.AUTHOR}",
        "built 2026-12-21",
        f"(C) 2026 {version.AUTHOR} - {version.URL}",
    ]


def test_startup_banner_prints_the_notice_for_a_newer_release(capsys, monkeypatch):
    from gillbates_github_release_checker import ReleaseState, ReleaseStatus

    def newer(running, repo, **_):
        return ReleaseStatus(ReleaseState.NEWER, repo, running, "2.0.0")

    monkeypatch.setattr("gillbates_github_release_checker.release_status", newer)
    print_banner()
    assert "A new version is available" in capsys.readouterr().out
def test_oversized_build_info_is_ignored(tmp_path):
    path = tmp_path / "BUILD_INFO"
    path.write_text("GIT_SHA=x\n" + "#" * version._MAX_BUILD_INFO_BYTES, encoding="utf-8")

    assert version.read_build_info(path) == {}


def test_build_info_with_invalid_utf8_is_ignored_instead_of_failing(tmp_path):
    path = tmp_path / "BUILD_INFO"
    path.write_bytes(b"GIT_SHA=\xff\xfe\n")
    assert version.read_build_info(path) == {}


def test_build_info_at_the_size_limit_is_read(tmp_path):
    path = tmp_path / "BUILD_INFO"
    line = "GIT_SHA=abc\n"
    path.write_text(line + "#" * (version._MAX_BUILD_INFO_BYTES - len(line)), encoding="utf-8")
    assert version.read_build_info(path) == {"GIT_SHA": "abc"}


def test_missing_build_info_file_is_ignored(tmp_path):
    assert version.read_build_info(tmp_path / "absent") == {}
