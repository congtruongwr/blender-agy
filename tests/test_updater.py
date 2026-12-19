from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest import mock

import pytest

from blender_agy import cli, updater
from blender_agy.updater import CmdResult


def _try_symlink(link: Path, target: Path, *, target_is_directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable in this environment: {exc}")


def _make_fake_el4_repo(root: Path, skill_names: tuple[str, ...] = ("blender-core",)) -> Path:
    repo = root / "el4-repo"
    (repo / ".git").mkdir(parents=True)
    for name in skill_names:
        skill_dir = repo / "skills" / name
        (skill_dir / "scripts").mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Test skill {name}\n---\n# {name}\n",
            encoding="utf-8",
        )
        if name == "blender-core":
            runner = skill_dir / "scripts" / "run_in_blender.py"
            runner.write_text("#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8")
            runner.chmod(0o755)
    return repo


def _make_fake_arjun_repo(root: Path) -> Path:
    repo = root / "arjun-repo"
    (repo / ".git").mkdir(parents=True)
    refs = repo / ".claude" / "skills" / "references"
    refs.mkdir(parents=True)
    for fname in (
        "reference-image-match.md",
        "reference-analysis-template.md",
        "visual-match-checklist.md",
        "naming-conventions.md",
    ):
        (refs / fname).write_text(f"# {fname}\nUse `get_viewport_screenshot`.\n", encoding="utf-8")

    archviz = repo / ".claude" / "skills" / "archviz"
    (archviz / "references").mkdir(parents=True)
    (archviz / "SKILL.md").write_text("---\nname: archviz\n---\n# Archviz\n", encoding="utf-8")
    (archviz / "references" / "cam.md").write_text("# Cam\n", encoding="utf-8")
    return repo


def _make_fake_blender(root: Path) -> Path:
    exe = root / "Blender"
    exe.write_text("#!/bin/sh\necho Blender 5.3.1\n", encoding="utf-8")
    exe.chmod(0o755)
    return exe


def _build_env(
    root: Path,
    *,
    prune_old_blender: bool = True,
    include_arjun: bool = True,
) -> tuple[updater.UpdateConfig, Path, Path, Path, Path, Path]:
    support = root / "support"
    (support / "5.2").mkdir(parents=True)
    (support / "5.3").mkdir(parents=True)
    cache = root / "cache"
    (cache / "essentials_53").mkdir(parents=True)
    (cache / "user_library").mkdir(parents=True)
    el4_repo = _make_fake_el4_repo(root)
    arjun_repo = _make_fake_arjun_repo(root)
    plugin = root / "plugin"
    exe = _make_fake_blender(root)
    cfg = updater.UpdateConfig(
        blender_support_dir=support,
        skills_repo_dir=el4_repo,
        arjun_repo_dir=arjun_repo,
        plugin_dir=plugin,
        uvx_bin=Path("/opt/bin/uvx"),
        agy_bin=Path("/opt/bin/agy"),
        git_bin=Path("/usr/bin/git"),
        blender_candidates=[exe],
        prune_old_blender=prune_old_blender,
        include_arjun=include_arjun,
    )
    return cfg, support, cache, el4_repo, arjun_repo, plugin


def test_default_run_cmd_keeps_stdout_and_stderr_separate() -> None:
    res = updater.default_run_cmd(
        [
            sys.executable,
            "-c",
            "import sys; print('{\"ok\": true}'); print('warning noise', file=sys.stderr)",
        ]
    )
    assert res.returncode == 0
    assert res.stdout.strip() == '{"ok": true}'
    assert "warning noise" in res.stderr
    assert "warning noise" not in res.stdout


def test_prune_old_blender_versions_numeric_and_preserves_non_versions_and_symlinks(
    tmp_path: Path,
) -> None:
    base = tmp_path / "support"
    base.mkdir()
    for name in ("4.5", "5.2", "5.3", "5.10", "custom_notes"):
        (base / name).mkdir()
        (base / name / "marker.txt").write_text("x", encoding="utf-8")
    external = tmp_path / "ext_target"
    external.mkdir()
    _try_symlink(base / "4.1", external, target_is_directory=True)

    planned = updater.prune_old_blender_versions(base, (5, 3), dry_run=True)
    assert sorted(p.name for p in planned) == ["4.5", "5.2"]
    assert (base / "5.2").is_dir()

    removed = updater.prune_old_blender_versions(base, (5, 3), dry_run=False)
    assert sorted(p.name for p in removed) == ["4.5", "5.2"]
    assert not (base / "4.5").exists()
    assert not (base / "5.2").exists()
    assert (base / "5.3").is_dir()
    assert (base / "5.10").is_dir()
    assert (base / "custom_notes").is_dir()
    assert (base / "4.1").is_symlink()
    assert external.is_dir()


def test_clean_addon_backups_only_removes_mcp_backups_and_skips_symlinks(tmp_path: Path) -> None:
    addons = tmp_path / "addons"
    addons.mkdir()
    mcp_bak = addons / "blender_mcp.py.bak"
    mcp_bak.write_text('bl_info = {"name": "MCP for Blender"}\n', encoding="utf-8")
    other_bak = addons / "rigify_custom.py.bak"
    other_bak.write_text('bl_info = {"name": "Rigify Custom"}\n', encoding="utf-8")
    outside = tmp_path / "real_outside.txt"
    outside.write_text("keep", encoding="utf-8")
    link_bak = addons / "linked_mcp.py.bak"
    _try_symlink(link_bak, outside)

    assert updater.clean_addon_backups(addons, dry_run=False) == []
    assert mcp_bak.is_file()

    addon = addons / "blender_mcp.py"
    addon.write_text("", encoding="utf-8")
    assert updater.clean_addon_backups(addons, dry_run=False) == []
    assert mcp_bak.is_file()

    addon.write_text('bl_info = {"name": "MCP for Blender", "version": (2, 9)}\n', encoding="utf-8")
    assert [p.name for p in updater.clean_addon_backups(addons, dry_run=True)] == [
        "blender_mcp.py.bak"
    ]
    assert mcp_bak.is_file()

    assert [p.name for p in updater.clean_addon_backups(addons, dry_run=False)] == [
        "blender_mcp.py.bak"
    ]
    assert not mcp_bak.exists()
    assert other_bak.is_file()
    assert link_bak.is_symlink()
    assert outside.is_file()


def test_sync_skills_combines_el4_and_curated_arjun_atomically(tmp_path: Path) -> None:
    el4_repo = _make_fake_el4_repo(tmp_path)
    arjun_repo = _make_fake_arjun_repo(tmp_path)
    plugin_skills = tmp_path / "plugin" / "skills"
    (plugin_skills / "stale-old-skill").mkdir(parents=True)
    (plugin_skills / "stale-old-skill" / "SKILL.md").write_text("old", encoding="utf-8")

    dry_count = updater.sync_skills(
        el4_repo / "skills",
        plugin_skills,
        skills_repo_root=el4_repo,
        arjun_repo_dir=arjun_repo,
        dry_run=True,
    )
    assert dry_count == 3
    assert (plugin_skills / "stale-old-skill").is_dir()

    live_count = updater.sync_skills(
        el4_repo / "skills",
        plugin_skills,
        skills_repo_root=el4_repo,
        arjun_repo_dir=arjun_repo,
        dry_run=False,
    )
    assert live_count == 3
    assert not (plugin_skills / "stale-old-skill").exists()
    assert (plugin_skills / "blender-core" / "SKILL.md").is_file()
    assert (plugin_skills / "blender-reference-match" / "SKILL.md").is_file()
    assert (plugin_skills / "blender-art-direction" / "SKILL.md").is_file()
    assert os.access(plugin_skills / "blender-core" / "scripts" / "run_in_blender.py", os.X_OK)


def test_sync_skills_rolls_back_on_swap_interrupt(tmp_path: Path) -> None:
    el4_repo = _make_fake_el4_repo(tmp_path)
    plugin_skills = tmp_path / "plugin" / "skills"
    (plugin_skills / "original").mkdir(parents=True)
    (plugin_skills / "original" / "SKILL.md").write_text("original", encoding="utf-8")

    real_rename = Path.rename
    calls = {"n": 0}

    def flaky_rename(self: Path, target: Path) -> Path:
        calls["n"] += 1
        # Allow moving plugin_skills -> backup, then fail moving staging -> plugin_skills
        if calls["n"] == 2:
            raise KeyboardInterrupt("simulated interrupt during swap")
        return real_rename(self, target)

    with (
        mock.patch.object(Path, "rename", flaky_rename),
        pytest.raises(KeyboardInterrupt),
    ):
        updater.sync_skills(
            el4_repo / "skills",
            plugin_skills,
            skills_repo_root=el4_repo,
            dry_run=False,
        )

    assert (plugin_skills / "original" / "SKILL.md").read_text(encoding="utf-8") == "original"


def test_sync_skills_rejects_empty_escaping_and_internal_dir_symlinks(tmp_path: Path) -> None:
    empty_el4 = tmp_path / "empty_skills"
    empty_el4.mkdir()
    plugin_skills = tmp_path / "plugin_skills"
    (plugin_skills / "existing-skill").mkdir(parents=True)
    (plugin_skills / "existing-skill" / "SKILL.md").write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="No valid skills"):
        updater.sync_skills(empty_el4, plugin_skills, dry_run=False)
    assert (plugin_skills / "existing-skill" / "SKILL.md").is_file()

    # Case A: Internal dir symlink inside EL4CTEO skill (C1 loop/escape prevention)
    el4_repo = _make_fake_el4_repo(tmp_path / "case_dir_link")
    helper = el4_repo / "skills" / "helper"
    helper.mkdir()
    (helper / "safe.txt").write_text("ok", encoding="utf-8")
    _try_symlink(
        el4_repo / "skills" / "blender-core" / "sub",
        helper,
        target_is_directory=True,
    )
    with pytest.raises(ValueError, match="directory symlink"):
        updater.sync_skills(
            el4_repo / "skills",
            plugin_skills,
            skills_repo_root=el4_repo,
            dry_run=False,
        )
    assert (plugin_skills / "existing-skill" / "SKILL.md").is_file()

    # Case B: Escaping file symlink inside EL4CTEO skill tree
    el4_repo2 = _make_fake_el4_repo(tmp_path / "case_file_escape")
    secret = tmp_path / "outside_secret.txt"
    secret.write_text("secret", encoding="utf-8")
    _try_symlink(el4_repo2 / "skills" / "blender-core" / "leak.txt", secret)
    with pytest.raises(ValueError, match="escaping"):
        updater.sync_skills(
            el4_repo2 / "skills",
            plugin_skills,
            skills_repo_root=el4_repo2,
            dry_run=False,
        )
    assert (plugin_skills / "existing-skill" / "SKILL.md").is_file()


def test_enable_addon_in_blender_strips_user_addons_and_checks_markers() -> None:
    exe = Path("/Applications/Blender.app/Contents/MacOS/Blender")
    seen_env: dict[str, str] = {}

    def fake_ok(cmd, env=None, cwd=None) -> CmdResult:
        seen_env.update(env or {})
        return CmdResult(0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}\n')

    with mock.patch.dict(os.environ, {"BLENDER_USER_ADDONS": "/tmp/hijack"}):
        ok, msg = updater.enable_addon_in_blender(exe, fake_ok)
    assert ok and "already" in msg
    assert "BLENDER_USER_ADDONS" not in seen_env

    ok_bad_rc, _ = updater.enable_addon_in_blender(
        exe,
        lambda cmd, **k: CmdResult(1, 'BLENDER_AGY_ENABLE {"already": [], "enabled": true}'),
    )
    assert not ok_bad_rc

    ok_err, msg_err = updater.enable_addon_in_blender(
        exe,
        lambda cmd, **k: CmdResult(
            0,
            'BLENDER_AGY_ENABLE {"already": [], "enabled": false, "error": "boom"}',
        ),
    )
    assert not ok_err and "boom" in msg_err

    ok_malformed, _ = updater.enable_addon_in_blender(
        exe,
        lambda cmd, **k: CmdResult(0, "BLENDER_AGY_ENABLE {bad"),
    )
    assert not ok_malformed


def test_run_update_preflight_fails_before_touching_disk(tmp_path: Path) -> None:
    cfg, support, _, _, _, plugin = _build_env(tmp_path)
    cfg.uvx_bin = None
    assert updater.run_update(cfg, version_probe=lambda _p: (5, 3, 1)) != 0
    assert (support / "5.2").is_dir()
    assert not plugin.exists()

    cfg.uvx_bin = Path("/opt/bin/uvx")
    cfg.git_bin = None
    assert updater.run_update(cfg, version_probe=lambda _p: (5, 3, 1)) != 0
    assert (support / "5.2").is_dir()
    assert not plugin.exists()

    cfg.git_bin = Path("/usr/bin/git")
    cfg.agy_bin = None
    cfg.skip_validate = False
    cfg.require_validate = True
    assert updater.run_update(cfg, version_probe=lambda _p: (5, 3, 1)) != 0
    assert (support / "5.2").is_dir()
    assert not plugin.exists()


def test_derive_support_dir_handles_standard_snap_and_portable_layouts(tmp_path: Path) -> None:
    fallback = tmp_path / "fallback"
    empty_env: dict[str, str] = {}

    # Exact fallback match is safe to prune
    fallback_addons = fallback / "5.3" / "scripts" / "addons"
    assert updater.derive_support_dir(fallback_addons, "5.3", fallback, env=empty_env) == (
        fallback,
        True,
    )

    # Snap / XDG `.config/blender` layout is safe to prune
    snap_addons = (
        tmp_path
        / "snap"
        / "blender"
        / "current"
        / ".config"
        / "blender"
        / "5.3"
        / "scripts"
        / "addons"
    )
    assert updater.derive_support_dir(snap_addons, "5.3", fallback, env=empty_env) == (
        snap_addons.parent.parent.parent,
        True,
    )

    # Flatpak layout is safe to prune
    flatpak_addons = (
        tmp_path
        / ".var"
        / "app"
        / "org.blender.Blender"
        / "config"
        / "blender"
        / "5.3"
        / "scripts"
        / "addons"
    )
    assert updater.derive_support_dir(flatpak_addons, "5.3", fallback, env=empty_env) == (
        flatpak_addons.parent.parent.parent,
        True,
    )

    # Arbitrary non-Blender directory matching .../5.3/scripts/addons MUST NOT be pruned (C1)
    arbitrary_addons = tmp_path / "srv" / "studio" / "5.3" / "scripts" / "addons"
    assert updater.derive_support_dir(arbitrary_addons, "5.3", fallback, env=empty_env) == (
        fallback,
        False,
    )

    # Env override BLENDER_USER_SCRIPTS / BLENDER_USER_RESOURCES disables pruning (C1)
    assert updater.derive_support_dir(
        fallback_addons, "5.3", fallback, env={"BLENDER_USER_SCRIPTS": str(tmp_path / "custom")}
    ) == (fallback, False)
    assert updater.derive_support_dir(
        fallback_addons, "5.3", fallback, env={"BLENDER_USER_RESOURCES": str(tmp_path / "res")}
    ) == (fallback, False)

    portable_addons = tmp_path / "blender_portable" / "portable" / "scripts" / "addons"
    assert updater.derive_support_dir(portable_addons, "5.3", fallback, env=empty_env) == (
        fallback,
        False,
    )

    custom_addons = tmp_path / "custom_scripts" / "my_addons"
    assert updater.derive_support_dir(custom_addons, "5.3", fallback, env=empty_env) == (
        fallback,
        False,
    )


def test_run_update_uses_probed_addons_dir_and_skips_prune_for_portable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg, support, _, _, _, _ = _build_env(tmp_path, prune_old_blender=True)
    portable_addons = tmp_path / "blender_portable" / "portable" / "scripts" / "addons"
    seen_addons_arg: list[str] = []

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        s = [str(c) for c in cmd]
        if "install-addon" in s:
            dest = Path(s[s.index("--addons-dir") + 1])
            seen_addons_arg.append(str(dest))
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return CmdResult(0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}')
        if "--which" in s:
            return CmdResult(0, str(cfg.blender_candidates[0]))
        if "--list" in s:
            return CmdResult(0, '{"ok": true, "tools": {"qa_check": "x"}}')
        return CmdResult(0, "abc1234")

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: portable_addons,
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert seen_addons_arg == [str(portable_addons)]
    assert (portable_addons / "blender_mcp.py").is_file()
    assert (support / "5.2").is_dir()
    out = capsys.readouterr().out
    assert "probed from Blender" in out
    assert "skipping older version pruning" in out


def test_run_update_auto_skips_validation_when_agy_missing_unless_required(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg, _, _, _, _, plugin = _build_env(tmp_path)
    cfg.agy_bin = None
    cfg.skip_validate = False
    cfg.require_validate = False
    called_cmds: list[list[str]] = []

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        s = [str(c) for c in cmd]
        called_cmds.append(s)
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return CmdResult(0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}')
        if "--which" in s:
            return CmdResult(0, str(cfg.blender_candidates[0]))
        if "--list" in s:
            return CmdResult(0, '{"ok": true, "tools": {"qa_check": "x"}}')
        return CmdResult(0, "abc1234")

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert not any("validate" in c for c in called_cmds)
    assert (plugin / "plugin.json").is_file()
    out = capsys.readouterr().out
    assert "WARNING: agy CLI not found" in out

    # Probe failure must warn and MUST NOT prune older config dirs
    assert (tmp_path / "support" / "5.2").is_dir()
    assert "Could not probe Blender's active scripts dir" in out

    # With require_validate=True, fails closed before touching disk
    cfg2, support2, _, _, _, plugin2 = _build_env(tmp_path / "req")
    cfg2.agy_bin = None
    cfg2.require_validate = True
    rc2 = updater.run_update(
        cfg2,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        env_warnings=list,
    )
    assert rc2 != 0
    assert (support2 / "5.2").is_dir()
    assert not plugin2.exists()


def test_run_update_prints_env_warnings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg, _, _, _, _, _ = _build_env(tmp_path)
    rc = updater.run_update(
        cfg,
        dry_run=True,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        is_blender_running=lambda: False,
        env_warnings=lambda: ["WSL detected test warning", "root detected test warning"],
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "WSL detected test warning" in out
    assert "root detected test warning" in out


def test_run_update_fail_closed_when_blender_missing(tmp_path: Path) -> None:
    cfg, support, _, _, _, plugin = _build_env(tmp_path)
    called: list[list[str]] = []
    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: None,
        run_cmd=lambda cmd, **k: called.append([str(c) for c in cmd]) or CmdResult(0, ""),
    )
    assert rc != 0
    assert called == []
    assert (support / "5.2").is_dir()
    assert not plugin.exists()


def test_run_update_live_happy_path_handles_stderr_noise_and_rechecks_running(
    tmp_path: Path,
) -> None:
    cfg, support, cache, _, _, plugin = _build_env(tmp_path, prune_old_blender=True)
    called_cmds: list[list[str]] = []
    install_envs: list[dict[str, str]] = []
    five_two_existed_during_install = False

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        nonlocal five_two_existed_during_install
        s = [str(c) for c in cmd]
        called_cmds.append(s)
        if "install-addon" in s:
            install_envs.append(dict(env or {}))
            five_two_existed_during_install = (support / "5.2").is_dir()
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text(
                'bl_info = {"name": "MCP for Blender", "version": (2, 9)}\n', encoding="utf-8"
            )
            (addons / "blender_mcp.py.bak").write_text("old", encoding="utf-8")
            (addons / "unrelated.py.bak").write_text("keep", encoding="utf-8")
        if "--background" in s:
            return CmdResult(
                0,
                'BLENDER_AGY_ENABLE {"already": [], "enabled": true, "error": null}\n',
                "Blender warning on stderr\n",
            )
        if "--which" in s:
            return CmdResult(0, str(cfg.blender_candidates[0]) + "\n", "deprecation warning\n")
        if "--list" in s:
            return CmdResult(0, '{"ok": true, "tools": {"qa_check": "x"}}\n', "stderr noise\n")
        return CmdResult(0, "abc1234\n")

    with mock.patch.dict(os.environ, {"BLENDER_USER_ADDONS": "/tmp/hijack"}, clear=False):
        os.environ.pop("BLENDER_USER_SCRIPTS", None)
        os.environ.pop("BLENDER_USER_RESOURCES", None)
        rc = updater.run_update(
            cfg,
            dry_run=False,
            version_probe=lambda _p: (5, 3, 1),
            addons_dir_probe=lambda _p: support / "5.3" / "scripts" / "addons",
            is_blender_running=lambda: False,
            env_warnings=list,
            run_cmd=fake_run,
        )

    assert rc == 0
    assert five_two_existed_during_install
    assert not (support / "5.2").exists()
    assert (cache / "essentials_53").is_dir()
    assert (cache / "user_library").is_dir()
    addons_dir = support / "5.3" / "scripts" / "addons"
    assert not (addons_dir / "blender_mcp.py.bak").exists()
    assert (addons_dir / "unrelated.py.bak").is_file()
    assert "BLENDER_USER_ADDONS" not in install_envs[0]
    assert not any(len(c) >= 3 and c[1:3] == ["cache", "clean"] for c in called_cmds)
    # Multi-branch clones MUST fetch explicit remote default branch `HEAD`
    fetch_cmds = [c for c in called_cmds if "fetch" in c]
    assert len(fetch_cmds) == 2
    assert all(c[-2:] == ["origin", "HEAD"] for c in fetch_cmds)
    assert (plugin / "plugin.json").is_file()
    assert (plugin / "mcp_config.json").is_file()
    assert (plugin / "rules" / "AGENTS.md").is_file()
    assert (plugin / "assets" / "logo.svg").is_file()
    assert (plugin / "skills" / "blender-core" / "SKILL.md").is_file()
    assert (plugin / "skills" / "blender-reference-match" / "SKILL.md").is_file()
    assert (plugin / "skills" / "blender-art-direction" / "SKILL.md").is_file()


def test_run_update_keep_old_blender_flag_preserves_old_dirs(tmp_path: Path) -> None:
    cfg, support, _, _, _, _ = _build_env(tmp_path, prune_old_blender=False)

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        s = [str(c) for c in cmd]
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return CmdResult(0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}')
        if "--which" in s:
            return CmdResult(0, str(cfg.blender_candidates[0]))
        if "--list" in s:
            return CmdResult(0, '{"ok": true, "tools": {"qa_check": "x"}}')
        return CmdResult(0, "ok")

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert (support / "5.2").is_dir()


def test_run_update_preserves_skills_when_arjun_fetch_fails(tmp_path: Path) -> None:
    cfg, _, _, _, arjun_repo, plugin = _build_env(tmp_path)
    (plugin / "skills" / "existing").mkdir(parents=True)
    (plugin / "skills" / "existing" / "SKILL.md").write_text("keep", encoding="utf-8")

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        s = [str(c) for c in cmd]
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return CmdResult(0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}')
        if "fetch" in s and str(arjun_repo) in s:
            return CmdResult(1, "", "fatal: arjun network failure")
        return CmdResult(0, "ok")

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=fake_run,
    )
    assert rc != 0
    assert (plugin / "skills" / "existing" / "SKILL.md").is_file()


def test_run_update_fresh_clone_when_repos_missing(tmp_path: Path) -> None:
    cfg, _, _, el4_repo, arjun_repo, plugin = _build_env(tmp_path)
    import shutil

    shutil.rmtree(el4_repo)
    shutil.rmtree(arjun_repo)
    cloned: list[str] = []

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        s = [str(c) for c in cmd]
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "clone" in s:
            dest = Path(s[-1])
            cloned.append(dest.name)
            if dest == el4_repo:
                _make_fake_el4_repo(tmp_path)
            else:
                _make_fake_arjun_repo(tmp_path)
        if "--background" in s:
            return CmdResult(0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}')
        if "--which" in s:
            return CmdResult(0, str(cfg.blender_candidates[0]))
        if "--list" in s:
            return CmdResult(0, '{"ok": true, "tools": {"qa_check": "x"}}')
        return CmdResult(0, "abc1234")

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert cloned == ["el4-repo", "arjun-repo"]
    assert (plugin / "skills" / "blender-reference-match" / "SKILL.md").is_file()


def test_run_update_dry_run_executes_zero_mutating_commands(tmp_path: Path) -> None:
    cfg, support, cache, _, _, plugin = _build_env(tmp_path)
    addons = support / "5.3" / "scripts" / "addons"
    addons.mkdir(parents=True)
    (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
    (addons / "blender_mcp.py.bak").write_text("old")

    called_cmds: list[list[str]] = []
    rc = updater.run_update(
        cfg,
        dry_run=True,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=lambda cmd, **k: called_cmds.append([str(c) for c in cmd]) or CmdResult(0, "ok"),
    )
    assert rc == 0
    assert called_cmds == []
    assert (support / "5.2").is_dir()
    assert (addons / "blender_mcp.py.bak").is_file()
    assert (cache / "essentials_53").is_dir()
    assert not plugin.exists()


def test_run_update_does_not_prune_old_versions_when_install_fails_or_missing_addon(
    tmp_path: Path,
) -> None:
    cfg, support, _, _, _, _ = _build_env(tmp_path)

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: support / "5.3" / "scripts" / "addons",
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=lambda cmd, **k: (
            CmdResult(1, "", "network error")
            if "install-addon" in [str(c) for c in cmd]
            else CmdResult(0, "ok")
        ),
    )
    assert rc != 0
    assert (support / "5.2").is_dir()

    rc2 = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: support / "5.3" / "scripts" / "addons",
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=lambda cmd, **k: CmdResult(0, "ok"),
    )
    assert rc2 != 0
    assert (support / "5.2").is_dir()


def test_run_update_skips_pruning_and_headless_enable_when_blender_running(tmp_path: Path) -> None:
    cfg, support, _, _, _, _ = _build_env(tmp_path)
    called_cmds: list[list[str]] = []

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        s = [str(c) for c in cmd]
        called_cmds.append(s)
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
            (addons / "blender_mcp.py.bak").write_text("old")
        if "--which" in s:
            return CmdResult(0, str(cfg.blender_candidates[0]))
        if "--list" in s:
            return CmdResult(0, '{"ok": true, "tools": {"qa_check": "x"}}')
        return CmdResult(0, "ok")

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: support / "5.3" / "scripts" / "addons",
        is_blender_running=lambda: True,
        env_warnings=list,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert (support / "5.2").is_dir()
    assert not any("--background" in c for c in called_cmds)
    assert not (support / "5.3" / "scripts" / "addons" / "blender_mcp.py.bak").exists()


def test_run_update_fails_on_empty_which_output(tmp_path: Path) -> None:
    cfg, _, _, _, _, _ = _build_env(tmp_path)

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        s = [str(c) for c in cmd]
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return CmdResult(0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}')
        if "--which" in s:
            return CmdResult(0, "\n")
        return CmdResult(0, "ok")

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=fake_run,
    )
    assert rc != 0


def test_sync_skills_replaces_dangling_symlink_and_rejects_curated_collision(
    tmp_path: Path,
) -> None:
    el4_repo = _make_fake_el4_repo(tmp_path, ("blender-core", "blender-reference-match"))
    arjun_repo = _make_fake_arjun_repo(tmp_path)
    plugin_skills = tmp_path / "plugin_skills"
    _try_symlink(plugin_skills, tmp_path / "does_not_exist")

    count = updater.sync_skills(
        el4_repo / "skills",
        plugin_skills,
        skills_repo_root=el4_repo,
        dry_run=False,
    )
    assert count == 2
    assert plugin_skills.is_dir() and not plugin_skills.is_symlink()

    with pytest.raises(ValueError, match="collide"):
        updater.sync_skills(
            el4_repo / "skills",
            plugin_skills,
            skills_repo_root=el4_repo,
            arjun_repo_dir=arjun_repo,
            dry_run=False,
        )
    assert (plugin_skills / "blender-core" / "SKILL.md").is_file()


def test_run_update_no_arjun_and_skip_validate(tmp_path: Path) -> None:
    cfg, _, _, _, arjun_repo, plugin = _build_env(tmp_path, include_arjun=False)
    cfg.skip_validate = True
    called_cmds: list[list[str]] = []

    def fake_run(cmd, env=None, cwd=None) -> CmdResult:
        s = [str(c) for c in cmd]
        called_cmds.append(s)
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return CmdResult(0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}')
        if "--which" in s:
            return CmdResult(0, str(cfg.blender_candidates[0]))
        if "--list" in s:
            return CmdResult(0, '{"ok": true, "tools": {"qa_check": "x"}}')
        return CmdResult(0, "ok")

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        addons_dir_probe=lambda _p: None,
        is_blender_running=lambda: False,
        env_warnings=list,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert not any(str(arjun_repo) in c for c in called_cmds)
    assert not any("validate" in c for c in called_cmds)
    assert (plugin / "skills" / "blender-core" / "SKILL.md").is_file()
    assert not (plugin / "skills" / "blender-reference-match").exists()


def test_cli_parses_flags_and_forwards_to_run_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parser = cli.build_parser()
    defaults = parser.parse_args([])
    assert defaults.dry_run is False
    assert defaults.keep_old_blender is False
    assert defaults.no_arjun is False
    assert defaults.skip_validate is False
    assert defaults.require_validate is False
    assert defaults.blender_exe is None
    assert defaults.plugin_dir is None

    # Mutually exclusive validation flags
    with pytest.raises(SystemExit):
        parser.parse_args(["--skip-validate", "--require-validate"])

    # Empty, whitespace, root, or regular-file overrides MUST be rejected
    existing_file = tmp_path / "not_a_dir.txt"
    existing_file.write_text("x", encoding="utf-8")
    root_dir = Path(tmp_path.anchor)
    for bad_args in (
        ["--plugin-dir", ""],
        ["--plugin-dir", "   "],
        ["--plugin-dir", str(existing_file)],
        ["--plugin-dir", str(root_dir)],
        ["--blender-exe", ""],
        ["--blender-exe", "   "],
    ):
        with pytest.raises(SystemExit):
            cli.main(bad_args)

    # Relative `./blender` MUST resolve to an absolute path in CWD (never bare `blender`)
    monkeypatch.chdir(tmp_path)
    custom_plugin = tmp_path / "custom-plugin"
    with mock.patch("blender_agy.cli.run_update", return_value=0) as run_mock:
        rc = cli.main(
            [
                "--dry-run",
                "--keep-old-blender",
                "--no-arjun",
                "--require-validate",
                "--blender-exe",
                "./blender",
                "--plugin-dir",
                str(custom_plugin),
            ]
        )
    assert rc == 0
    cfg, kwargs = run_mock.call_args.args[0], run_mock.call_args.kwargs
    assert kwargs["dry_run"] is True
    assert cfg.prune_old_blender is False
    assert cfg.include_arjun is False
    assert cfg.skip_validate is False
    assert cfg.require_validate is True
    assert cfg.blender_candidates == [tmp_path / "blender"]
    assert cfg.blender_candidates[0].is_absolute()
    assert cfg.plugin_dir == custom_plugin
