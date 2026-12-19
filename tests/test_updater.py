from __future__ import annotations

import os
from pathlib import Path
from unittest import mock

import pytest

from blender_agy import cli, updater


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
        blender_candidates=[exe],
        prune_old_blender=prune_old_blender,
        include_arjun=include_arjun,
    )
    return cfg, support, cache, el4_repo, arjun_repo, plugin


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
    (base / "4.1").symlink_to(external)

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
    link_bak.symlink_to(outside)

    # Missing blender_mcp.py -> refuse
    assert updater.clean_addon_backups(addons, dry_run=False) == []
    assert mcp_bak.is_file()

    # Empty blender_mcp.py -> refuse
    addon = addons / "blender_mcp.py"
    addon.write_text("", encoding="utf-8")
    assert updater.clean_addon_backups(addons, dry_run=False) == []
    assert mcp_bak.is_file()

    # Valid addon -> remove only MCP backup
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
        arjun_repo_dir=arjun_repo,
        dry_run=True,
    )
    assert dry_count == 3
    assert (plugin_skills / "stale-old-skill").is_dir()

    live_count = updater.sync_skills(
        el4_repo / "skills",
        plugin_skills,
        arjun_repo_dir=arjun_repo,
        dry_run=False,
    )
    assert live_count == 3
    assert not (plugin_skills / "stale-old-skill").exists()
    assert (plugin_skills / "blender-core" / "SKILL.md").is_file()
    assert (plugin_skills / "blender-reference-match" / "SKILL.md").is_file()
    assert (plugin_skills / "blender-art-direction" / "SKILL.md").is_file()
    assert os.access(plugin_skills / "blender-core" / "scripts" / "run_in_blender.py", os.X_OK)


def test_sync_skills_fails_closed_on_empty_el4_or_escaping_symlink(tmp_path: Path) -> None:
    empty_el4 = tmp_path / "empty_skills"
    empty_el4.mkdir()
    plugin_skills = tmp_path / "plugin_skills"
    (plugin_skills / "existing-skill").mkdir(parents=True)
    (plugin_skills / "existing-skill" / "SKILL.md").write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="No valid skills"):
        updater.sync_skills(empty_el4, plugin_skills, dry_run=False)
    assert (plugin_skills / "existing-skill" / "SKILL.md").is_file()

    el4_repo = _make_fake_el4_repo(tmp_path)
    secret = tmp_path / "outside_secret.txt"
    secret.write_text("secret", encoding="utf-8")
    (el4_repo / "skills" / "blender-core" / "leak.txt").symlink_to(secret)
    with pytest.raises(ValueError, match="escaping"):
        updater.sync_skills(el4_repo / "skills", plugin_skills, dry_run=False)
    assert (plugin_skills / "existing-skill" / "SKILL.md").is_file()


def test_enable_addon_in_blender_checks_rc_and_markers() -> None:
    exe = Path("/Applications/Blender.app/Contents/MacOS/Blender")
    ok, msg = updater.enable_addon_in_blender(
        exe,
        lambda cmd, **k: (0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}'),
    )
    assert ok and "already" in msg

    ok_bad_rc, _ = updater.enable_addon_in_blender(
        exe,
        lambda cmd, **k: (1, 'BLENDER_AGY_ENABLE {"already": [], "enabled": true}'),
    )
    assert not ok_bad_rc

    ok_err, msg_err = updater.enable_addon_in_blender(
        exe,
        lambda cmd, **k: (
            0,
            'BLENDER_AGY_ENABLE {"already": [], "enabled": false, "error": "boom"}',
        ),
    )
    assert not ok_err and "boom" in msg_err

    ok_malformed, _ = updater.enable_addon_in_blender(
        exe,
        lambda cmd, **k: (0, "BLENDER_AGY_ENABLE {bad"),
    )
    assert not ok_malformed


def test_run_update_fail_closed_when_blender_missing(tmp_path: Path) -> None:
    cfg, support, _, _, _, plugin = _build_env(tmp_path)
    called: list[list[str]] = []
    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: None,
        run_cmd=lambda cmd, **k: called.append([str(c) for c in cmd]) or (0, ""),
    )
    assert rc != 0
    assert called == []
    assert (support / "5.2").is_dir()
    assert not plugin.exists()


def test_run_update_live_happy_path_bootstraps_prunes_default_and_syncs_30_style_skills(
    tmp_path: Path,
) -> None:
    cfg, support, cache, _, _, plugin = _build_env(tmp_path, prune_old_blender=True)
    called_cmds: list[list[str]] = []
    install_envs: list[dict[str, str]] = []
    five_two_existed_during_install = False

    def fake_run(cmd, env=None, cwd=None):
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
            return 0, 'BLENDER_AGY_ENABLE {"already": [], "enabled": true, "error": null}'
        if "--list" in s:
            return 0, '{"ok": true, "tools": {"qa_check": "x"}}'
        return 0, "ok"

    with mock.patch.dict(os.environ, {"BLENDER_USER_ADDONS": "/tmp/hijack"}):
        rc = updater.run_update(
            cfg,
            dry_run=False,
            version_probe=lambda _p: (5, 3, 1),
            is_blender_running=lambda: False,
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
    # Plugin shell bootstrapped + 3 skills (1 EL4CTEO + 2 curated arjun988)
    assert (plugin / "plugin.json").is_file()
    assert (plugin / "mcp_config.json").is_file()
    assert (plugin / "rules" / "AGENTS.md").is_file()
    assert (plugin / "assets" / "logo.svg").is_file()
    assert (plugin / "skills" / "blender-core" / "SKILL.md").is_file()
    assert (plugin / "skills" / "blender-reference-match" / "SKILL.md").is_file()
    assert (plugin / "skills" / "blender-art-direction" / "SKILL.md").is_file()


def test_run_update_keep_old_blender_flag_preserves_old_dirs(tmp_path: Path) -> None:
    cfg, support, _, _, _, _ = _build_env(tmp_path, prune_old_blender=False)

    def fake_run(cmd, env=None, cwd=None):
        s = [str(c) for c in cmd]
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return 0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}'
        if "--list" in s:
            return 0, '{"ok": true, "tools": {"qa_check": "x"}}'
        return 0, "ok"

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        is_blender_running=lambda: False,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert (support / "5.2").is_dir()


def test_run_update_preserves_skills_when_arjun_pull_fails(tmp_path: Path) -> None:
    cfg, _, _, _, arjun_repo, plugin = _build_env(tmp_path)
    (plugin / "skills" / "existing").mkdir(parents=True)
    (plugin / "skills" / "existing" / "SKILL.md").write_text("keep", encoding="utf-8")

    def fake_run(cmd, env=None, cwd=None):
        s = [str(c) for c in cmd]
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return 0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}'
        if "pull" in s and str(arjun_repo) in s:
            return 1, "fatal: arjun network failure"
        return 0, "ok"

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        is_blender_running=lambda: False,
        run_cmd=fake_run,
    )
    assert rc != 0
    assert (plugin / "skills" / "existing" / "SKILL.md").is_file()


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
        is_blender_running=lambda: False,
        run_cmd=lambda cmd, **k: called_cmds.append([str(c) for c in cmd]) or (0, "ok"),
    )
    assert rc == 0
    assert called_cmds == []
    assert (support / "5.2").is_dir()
    assert (addons / "blender_mcp.py.bak").is_file()
    assert (cache / "essentials_53").is_dir()
    assert not plugin.exists()


def test_cli_parses_flags_and_defaults_prune_true() -> None:
    parser = cli.build_parser()
    defaults = parser.parse_args([])
    assert defaults.dry_run is False
    assert defaults.keep_old_blender is False
    assert defaults.no_arjun is False
    assert defaults.skip_validate is False

    custom = parser.parse_args(["--dry-run", "--keep-old-blender", "--no-arjun", "--skip-validate"])
    assert custom.dry_run is True
    assert custom.keep_old_blender is True
    assert custom.no_arjun is True
    assert custom.skip_validate is True


def test_run_update_does_not_prune_old_versions_when_install_fails_or_missing_addon(
    tmp_path: Path,
) -> None:
    cfg, support, _, _, _, _ = _build_env(tmp_path)

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        is_blender_running=lambda: False,
        run_cmd=lambda cmd, **k: (
            (1, "network error") if "install-addon" in [str(c) for c in cmd] else (0, "ok")
        ),
    )
    assert rc != 0
    assert (support / "5.2").is_dir()

    rc2 = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        is_blender_running=lambda: False,
        run_cmd=lambda cmd, **k: (0, "ok"),
    )
    assert rc2 != 0
    assert (support / "5.2").is_dir()


def test_run_update_skips_pruning_and_headless_enable_when_blender_running(tmp_path: Path) -> None:
    cfg, support, _, _, _, _ = _build_env(tmp_path)
    called_cmds: list[list[str]] = []

    def fake_run(cmd, env=None, cwd=None):
        s = [str(c) for c in cmd]
        called_cmds.append(s)
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
            (addons / "blender_mcp.py.bak").write_text("old")
        if "--list" in s:
            return 0, '{"ok": true, "tools": {"qa_check": "x"}}'
        return 0, "ok"

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        is_blender_running=lambda: True,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert (support / "5.2").is_dir()
    assert not any("--background" in c for c in called_cmds)
    assert not (support / "5.3" / "scripts" / "addons" / "blender_mcp.py.bak").exists()


def test_sync_skills_replaces_dangling_symlink_and_rejects_curated_collision(
    tmp_path: Path,
) -> None:
    el4_repo = _make_fake_el4_repo(tmp_path, ("blender-core", "blender-reference-match"))
    arjun_repo = _make_fake_arjun_repo(tmp_path)
    plugin_skills = tmp_path / "plugin_skills"
    plugin_skills.symlink_to(tmp_path / "does_not_exist")

    # Without arjun, dangling symlink is cleanly replaced
    count = updater.sync_skills(el4_repo / "skills", plugin_skills, dry_run=False)
    assert count == 2
    assert plugin_skills.is_dir() and not plugin_skills.is_symlink()

    # With arjun colliding on blender-reference-match, fail closed & preserve previous dir
    with pytest.raises(ValueError, match="collide"):
        updater.sync_skills(
            el4_repo / "skills",
            plugin_skills,
            arjun_repo_dir=arjun_repo,
            dry_run=False,
        )
    assert (plugin_skills / "blender-core" / "SKILL.md").is_file()


def test_run_update_no_arjun_and_skip_validate(tmp_path: Path) -> None:
    cfg, _, _, _, arjun_repo, plugin = _build_env(tmp_path, include_arjun=False)
    cfg.skip_validate = True
    called_cmds: list[list[str]] = []

    def fake_run(cmd, env=None, cwd=None):
        s = [str(c) for c in cmd]
        called_cmds.append(s)
        if "install-addon" in s:
            addons = Path(s[s.index("--addons-dir") + 1])
            addons.mkdir(parents=True, exist_ok=True)
            (addons / "blender_mcp.py").write_text('bl_info = {"version": (2, 9)}\n')
        if "--background" in s:
            return 0, 'BLENDER_AGY_ENABLE {"already": ["blender_mcp"], "enabled": false}'
        if "--list" in s:
            return 0, '{"ok": true, "tools": {"qa_check": "x"}}'
        return 0, "ok"

    rc = updater.run_update(
        cfg,
        dry_run=False,
        version_probe=lambda _p: (5, 3, 1),
        is_blender_running=lambda: False,
        run_cmd=fake_run,
    )
    assert rc == 0
    assert not any(str(arjun_repo) in c for c in called_cmds)
    assert not any("validate" in c for c in called_cmds)
    assert (plugin / "skills" / "blender-core" / "SKILL.md").is_file()
    assert not (plugin / "skills" / "blender-reference-match").exists()


def test_cli_main_forwards_flags_to_run_update() -> None:
    with mock.patch("blender_agy.cli.run_update", return_value=0) as run_mock:
        rc = cli.main(["--dry-run", "--keep-old-blender", "--no-arjun", "--skip-validate"])
    assert rc == 0
    cfg, kwargs = run_mock.call_args.args[0], run_mock.call_args.kwargs
    assert kwargs["dry_run"] is True
    assert cfg.prune_old_blender is False
    assert cfg.include_arjun is False
    assert cfg.skip_validate is True
