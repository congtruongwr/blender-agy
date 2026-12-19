from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from unittest import mock

import pytest

from blender_agy import platform_env as pe


def _try_symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable in this environment: {exc}")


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
    assert pe.default_blender_support_dir(system="Windows", home=home, env={"APPDATA": ""}) == (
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


def test_default_blender_globs_cover_windows_per_user_and_empty_env(tmp_path: Path) -> None:
    win_globs = pe._default_blender_globs(
        "Windows",
        tmp_path,
        {"ProgramFiles": "", "ProgramFiles(x86)": "", "LOCALAPPDATA": ""},
    )
    joined = "\n".join(win_globs)
    assert "Blender Foundation" in joined
    assert "Steam" in joined
    assert str(tmp_path / "AppData" / "Local" / "Programs" / "Blender Foundation") in joined
    assert str(tmp_path / "AppData" / "Local" / "Blender Foundation") in joined
    assert str(tmp_path / "scoop" / "apps" / "blender" / "current" / "blender.exe") in joined
    assert all(not g.startswith("Blender Foundation") for g in win_globs)


def test_probe_blender_addons_dir_parses_marker_strips_user_addons_and_falls_back(
    tmp_path: Path,
) -> None:
    exe = tmp_path / "Blender"
    scripts_dir = tmp_path / "portable" / "scripts"
    seen_cmd: list[str] = []
    seen_env: dict[str, str] = {}

    def fake_ok(cmd, capture_output, text, errors, timeout, env):
        seen_cmd[:] = list(cmd)
        seen_env.update(env)
        marker = json.dumps({"scripts": str(scripts_dir)})
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=f"noise line\nBLENDER_AGY_SCRIPTS {marker}\n",
            stderr="stderr warning noise\n",
        )

    with (
        mock.patch.dict(os.environ, {"BLENDER_USER_ADDONS": "/tmp/hijack"}),
        mock.patch("subprocess.run", side_effect=fake_ok),
    ):
        result = pe.probe_blender_addons_dir(exe)

    assert result == scripts_dir / "addons"
    assert "--factory-startup" in seen_cmd
    assert "--background" in seen_cmd
    assert "--python-exit-code" in seen_cmd
    assert "BLENDER_USER_ADDONS" not in seen_env

    # Failure / invalid marker variants -> None
    bad_stdout_cases = (
        json.dumps({"scripts": "relative/scripts"}),
        json.dumps({"scripts": ""}),
        json.dumps({"scripts": "   "}),
        json.dumps({"scripts": None}),
        json.dumps({"scripts": str(scripts_dir) + "\x00bad"}),
        json.dumps(["not", "a", "dict"]),
        "{bad",
    )
    for bad_payload in bad_stdout_cases:
        with mock.patch(
            "subprocess.run",
            return_value=subprocess.CompletedProcess(
                [], 0, stdout=f"BLENDER_AGY_SCRIPTS {bad_payload}\n"
            ),
        ):
            assert pe.probe_blender_addons_dir(exe) is None

    # Exit 0 with no marker line -> None
    with mock.patch(
        "subprocess.run",
        return_value=subprocess.CompletedProcess([], 0, stdout="Blender 5.3.1\n"),
    ):
        assert pe.probe_blender_addons_dir(exe) is None

    # Non-zero exit code -> None
    valid_marker = json.dumps({"scripts": str(scripts_dir)})
    with mock.patch(
        "subprocess.run",
        return_value=subprocess.CompletedProcess(
            [], 1, stdout=f"BLENDER_AGY_SCRIPTS {valid_marker}\n"
        ),
    ):
        assert pe.probe_blender_addons_dir(exe) is None

    # TimeoutExpired & OSError -> None
    with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("blender", 30)):
        assert pe.probe_blender_addons_dir(exe) is None
    with mock.patch("subprocess.run", side_effect=OSError("missing blender")):
        assert pe.probe_blender_addons_dir(exe) is None


def test_detect_env_warnings_flags_wsl_and_root_sudo() -> None:
    assert pe.detect_env_warnings(system="Darwin", release="24.0.0", env={}, euid=501) == []
    assert pe.detect_env_warnings(system="Linux", release="6.8.0-generic", env={}, euid=1000) == []
    assert pe.detect_env_warnings(system="Windows", release="11", env={}, euid=0) == []

    # WSL via WSL_DISTRO_NAME, WSL_INTEROP, or kernel release string
    for rel, env in (
        ("6.6.0", {"WSL_DISTRO_NAME": "Ubuntu"}),
        ("6.6.0", {"WSL_INTEROP": "/run/WSL/1_interop"}),
        ("5.15.153.1-microsoft-standard-WSL2", {}),
    ):
        warnings = pe.detect_env_warnings(system="Linux", release=rel, env=env, euid=1000)
        assert any("WSL" in w for w in warnings), warnings

    # root / sudo on POSIX
    root_warnings = pe.detect_env_warnings(system="Linux", release="6.8.0", env={}, euid=0)
    assert any("root" in w.lower() or "sudo" in w.lower() for w in root_warnings)

    sudo_warnings = pe.detect_env_warnings(
        system="Darwin", release="24.0.0", env={"SUDO_USER": "alice"}, euid=501
    )
    assert any("sudo_user" in w.lower() for w in sudo_warnings)
    assert not any("root's home" in w.lower() for w in sudo_warnings)


def test_discover_blender_candidates_respects_env_whitespace_and_deduplicates(
    tmp_path: Path,
) -> None:
    real_exe = tmp_path / "blender_real"
    real_exe.write_text("#!/bin/sh\necho Blender 5.3.1\n", encoding="utf-8")
    real_exe.chmod(0o755)
    link_exe = tmp_path / "blender_link"
    _try_symlink(link_exe, real_exe)

    with mock.patch("shutil.which", return_value=str(link_exe)):
        found = pe.discover_blender_candidates(
            system="Linux",
            home=tmp_path,
            env={"BLENDER_EXE": f"  {real_exe}  "},
            globs=(),
        )
    assert found == [real_exe]


def test_default_is_blender_running_posix_uses_portable_pgrep_and_fails_safe() -> None:
    with (
        mock.patch("shutil.which", return_value="/usr/bin/pgrep"),
        mock.patch("os.access", return_value=True),
    ):
        with mock.patch(
            "subprocess.run", return_value=subprocess.CompletedProcess([], 0, "123\n")
        ) as run_mock:
            assert pe.default_is_blender_running(system="Darwin") is True
            assert run_mock.call_args.args[0] == ["/usr/bin/pgrep", "-x", "[bB]lender"]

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


def test_resolve_executable_prefers_absolute_path_ignores_cwd_and_falls_back(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    local_bin = home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    local_uvx = local_bin / "uvx"
    local_uvx.write_text("#!/bin/sh\n", encoding="utf-8")
    local_uvx.chmod(0o755)

    active_bin = tmp_path / "active_bin"
    active_bin.mkdir()
    active_uvx = active_bin / "uvx"
    active_uvx.write_text("#!/bin/sh\n", encoding="utf-8")
    active_uvx.chmod(0o755)

    # Active PATH entry wins over ~/.local/bin
    env_with_active = {"PATH": f".{os.pathsep}{active_bin}"}
    assert pe.resolve_executable("uvx", system="Darwin", home=home, env=env_with_active) == (
        active_uvx
    )

    # Relative CWD entry is stripped from PATH -> falls back to ~/.local/bin
    assert pe.resolve_executable("uvx", system="Darwin", home=home, env={"PATH": "."}) == local_uvx

    # Missing binary returns None instead of fabricating a nonexistent path
    assert pe.resolve_executable("agy", system="Darwin", home=home, env={"PATH": ""}) is None

    # Windows quoted PATH & PATHEXT resolution (and ignores CWD even if uvx.exe sits there)
    win_bin = tmp_path / "win bin"
    win_bin.mkdir()
    win_uvx = win_bin / "uvx.exe"
    win_uvx.write_text("exe", encoding="utf-8")
    win_env = {"PATH": f'.;"{win_bin}"', "PATHEXT": ".EXE;.CMD"}
    assert pe.resolve_executable("uvx", system="Windows", home=home, env=win_env) == win_uvx
