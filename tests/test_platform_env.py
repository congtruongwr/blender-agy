from __future__ import annotations

import subprocess
from pathlib import Path
from unittest import mock

from blender_agy import platform_env as pe


def test_parse_blender_version_valid_and_invalid() -> None:
    assert pe.parse_blender_version("Blender 5.3.1\n\tbuild date: 2026-12-08\n") == (5, 3, 1)
    assert pe.parse_blender_version("Blender 5.10.0") == (5, 10, 0)
    assert pe.parse_blender_version("Blender 5.3") == (5, 3, 0)
    assert pe.parse_blender_version("") is None
    assert pe.parse_blender_version("Not Blender output") is None


def test_select_newest_blender_picks_highest_numeric_tuple() -> None:
    candidates = [
        Path("/Applications/Blender 5.2.app/Contents/MacOS/Blender"),
        Path("/Applications/Blender 5.10.app/Contents/MacOS/Blender"),
        Path("/Applications/Blender 5.3.app/Contents/MacOS/Blender"),
    ]
    versions = {
        candidates[0]: (5, 2, 9),
        candidates[1]: (5, 10, 0),
        candidates[2]: (5, 3, 1),
    }
    assert pe.select_newest_blender(candidates, version_probe=versions.get) == (
        candidates[1],
        (5, 10, 0),
    )


def test_select_newest_blender_returns_none_when_all_unparseable() -> None:
    candidates = [Path("/Applications/Broken.app/Contents/MacOS/Blender")]
    assert pe.select_newest_blender(candidates, version_probe=lambda _p: None) is None


def test_default_paths_across_platforms(tmp_path: Path) -> None:
    home = tmp_path / "home"

    assert pe.default_blender_support_dir(system="Darwin", home=home, env={}) == (
        home / "Library" / "Application Support" / "Blender"
    )
    assert pe.default_blender_support_dir(system="Linux", home=home, env={}) == (
        home / ".config" / "blender"
    )
    assert pe.default_blender_support_dir(
        system="Linux", home=home, env={"XDG_CONFIG_HOME": str(tmp_path / "xdg")}
    ) == (tmp_path / "xdg" / "blender")
    assert pe.default_blender_support_dir(
        system="Windows", home=home, env={"APPDATA": str(tmp_path / "roaming")}
    ) == (tmp_path / "roaming" / "Blender Foundation" / "Blender")
    assert pe.default_blender_support_dir(system="Windows", home=home, env={}) == (
        home / "AppData" / "Roaming" / "Blender Foundation" / "Blender"
    )

    assert pe.default_data_dir(system="Darwin", home=home, env={}) == (
        home / ".local" / "share" / "blender-studio"
    )
    assert pe.default_data_dir(
        system="Linux", home=home, env={"XDG_DATA_HOME": str(tmp_path / "data")}
    ) == (tmp_path / "data" / "blender-studio")
    assert pe.default_data_dir(
        system="Windows", home=home, env={"LOCALAPPDATA": str(tmp_path / "local")}
    ) == (tmp_path / "local" / "blender-studio")

    assert pe.default_plugin_dir(home=home) == (
        home / ".gemini" / "config" / "plugins" / "blender-studio"
    )


def test_discover_blender_candidates_respects_env_and_deduplicates(tmp_path: Path) -> None:
    real_exe = tmp_path / "blender_real"
    real_exe.write_text("#!/bin/sh\necho Blender 5.3.1\n", encoding="utf-8")
    real_exe.chmod(0o755)
    link_exe = tmp_path / "blender_link"
    link_exe.symlink_to(real_exe)

    with mock.patch("shutil.which", return_value=str(link_exe)):
        found = pe.discover_blender_candidates(
            system="Linux",
            home=tmp_path,
            env={"BLENDER_EXE": str(real_exe)},
            extra_globs=(),
        )
    assert found == [real_exe]


def test_default_is_blender_running_posix_and_fail_safe() -> None:
    with (
        mock.patch("shutil.which", return_value="/usr/bin/pgrep"),
        mock.patch("os.access", return_value=True),
    ):
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "123\n")):
            assert pe.default_is_blender_running(system="Darwin") is True
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, "")):
            assert pe.default_is_blender_running(system="Linux") is False
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 2, "")):
            assert pe.default_is_blender_running(system="Darwin") is True
        with mock.patch("subprocess.run", side_effect=OSError("pgrep missing")):
            assert pe.default_is_blender_running(system="Darwin") is True


def test_default_is_blender_running_windows_and_fail_safe() -> None:
    with mock.patch(
        "subprocess.run",
        return_value=subprocess.CompletedProcess(
            [], 0, "blender.exe   4321 Console   1   120,000 K\n"
        ),
    ):
        assert pe.default_is_blender_running(system="Windows") is True

    with mock.patch(
        "subprocess.run",
        return_value=subprocess.CompletedProcess(
            [], 0, "INFO: No tasks are running which match the specified criteria.\n"
        ),
    ):
        assert pe.default_is_blender_running(system="Windows") is False

    with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, "")):
        assert pe.default_is_blender_running(system="Windows") is True

    with mock.patch("subprocess.run", side_effect=OSError("tasklist missing")):
        assert pe.default_is_blender_running(system="Windows") is True


def test_resolve_executable_prefers_local_bin_then_path(tmp_path: Path) -> None:
    home = tmp_path / "home"
    local_bin = home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    uvx = local_bin / "uvx"
    uvx.write_text("#!/bin/sh\n", encoding="utf-8")
    uvx.chmod(0o755)

    assert pe.resolve_executable("uvx", system="Darwin", home=home) == uvx

    with mock.patch("shutil.which", return_value="/usr/local/bin/agy"):
        resolved = pe.resolve_executable("agy", system="Darwin", home=home)
        assert resolved == Path("/usr/local/bin/agy")

    with mock.patch("shutil.which", return_value=None):
        assert pe.resolve_executable("agy", system="Darwin", home=home) == (local_bin / "agy")
