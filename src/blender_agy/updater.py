"""Core fail-closed updater pipeline for Antigravity's `blender-studio` plugin."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from blender_agy.curated import (
    ARJUN_SKILLS_REPO_URL,
    compile_curated_skills,
    validate_no_escaping_symlinks,
)
from blender_agy.platform_env import (
    default_blender_support_dir,
    default_data_dir,
    default_is_blender_running,
    default_plugin_dir,
    discover_blender_candidates,
    probe_blender_version,
    resolve_executable,
    select_newest_blender,
)
from blender_agy.plugin_shell import MCP_PACKAGE, bootstrap_plugin_shell

EL4_SKILLS_REPO_URL = "https://github.com/EL4CTEO/blender-skills.git"
PYTHON_PIN = "3.12"

_DIR_VER_RE = re.compile(r"^(\d+)\.(\d+)$")
_BL_INFO_BLOCK_RE = re.compile(r"bl_info\s*=\s*\{(?P<body>[^}]*)\}", re.DOTALL)
_ADDON_VER_RE = re.compile(r"""["']version["']\s*:\s*\((\d+)\s*,\s*(\d+)(?:\s*,\s*(\d+))?\s*\)""")
_MCP_ADDON_NAME_RE = re.compile(r"""["']name["']\s*:\s*["'](?:MCP for Blender|Blender MCP)["']""")

_ENABLE_ADDON_EXPR = r"""
import json, sys
import addon_utils, bpy
module = sys.argv[sys.argv.index("--") + 1]
names = {"MCP for Blender", "Blender MCP"}
result = {"already": [], "enabled": False, "error": None}
try:
    enabled = {a.module for a in bpy.context.preferences.addons}
    for mod in addon_utils.modules(refresh=True):
        if mod.__name__ in enabled and addon_utils.module_bl_info(mod).get("name") in names:
            result["already"].append(mod.__name__)
    if not result["already"]:
        if addon_utils.enable(module, default_set=True) is not None:
            saved = bpy.ops.wm.save_userpref()
            if saved == {"FINISHED"}:
                result["enabled"] = True
            else:
                result["error"] = f"save_userpref returned {saved!r}"
        else:
            result["error"] = f"Blender could not load {module}"
except Exception as exc:
    result["error"] = str(exc)
print("BLENDER_AGY_ENABLE " + json.dumps(result))
""".strip()

RunCmd = Callable[..., tuple[int, str]]


@dataclass
class UpdateConfig:
    blender_support_dir: Path
    skills_repo_dir: Path
    arjun_repo_dir: Path
    plugin_dir: Path
    uvx_bin: Path
    agy_bin: Path
    blender_candidates: list[Path] = field(default_factory=discover_blender_candidates)
    python_pin: str = PYTHON_PIN
    prune_old_blender: bool = True
    include_arjun: bool = True
    skip_validate: bool = False

    @classmethod
    def default(
        cls,
        *,
        prune_old_blender: bool = True,
        include_arjun: bool = True,
        skip_validate: bool = False,
    ) -> UpdateConfig:
        data_dir = default_data_dir()
        return cls(
            blender_support_dir=default_blender_support_dir(),
            skills_repo_dir=data_dir / "blender-skills",
            arjun_repo_dir=data_dir / "arjun988-blender-skills",
            plugin_dir=default_plugin_dir(),
            uvx_bin=resolve_executable("uvx"),
            agy_bin=resolve_executable("agy"),
            prune_old_blender=prune_old_blender,
            include_arjun=include_arjun,
            skip_validate=skip_validate,
        )


def default_run_cmd(
    cmd: Sequence[str],
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            list(cmd),
            env=env,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    combined = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
    return proc.returncode, combined


def prune_old_blender_versions(
    blender_support_dir: Path,
    keep_major_minor: tuple[int, int],
    dry_run: bool = False,
) -> list[Path]:
    if not blender_support_dir.is_dir():
        return []
    targets: list[Path] = []
    for entry in sorted(blender_support_dir.iterdir()):
        if not entry.is_dir() or entry.is_symlink():
            continue
        match = _DIR_VER_RE.match(entry.name)
        if not match:
            continue
        ver = (int(match.group(1)), int(match.group(2)))
        if ver < keep_major_minor:
            targets.append(entry)
    if not dry_run:
        for path in targets:
            shutil.rmtree(path)
    return targets


def _is_mcp_addon_backup(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    if path.name == "blender_mcp.py.bak":
        return True
    if not path.name.endswith(".py.bak"):
        return False
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:4096]
    except OSError:
        return False
    return _MCP_ADDON_NAME_RE.search(head) is not None


def clean_addon_backups(addons_dir: Path, dry_run: bool = False) -> list[Path]:
    if not addons_dir.is_dir():
        return []
    addon_file = addons_dir / "blender_mcp.py"
    if addon_file.is_symlink() or not addon_file.is_file() or addon_file.stat().st_size == 0:
        return []
    targets = sorted(p for p in addons_dir.glob("*.bak") if _is_mcp_addon_backup(p))
    if not dry_run:
        for path in targets:
            path.unlink()
    return targets


def read_addon_version(addon_file: Path) -> str:
    if not addon_file.is_file():
        return "unknown"
    text = addon_file.read_text(encoding="utf-8", errors="ignore")
    block = _BL_INFO_BLOCK_RE.search(text)
    search_space = block.group("body") if block else text[:4096]
    match = _ADDON_VER_RE.search(search_space)
    if not match:
        return "unknown"
    parts = [match.group(1), match.group(2)]
    if match.group(3):
        parts.append(match.group(3))
    return ".".join(parts)


def sync_skills(
    repo_skills_dir: Path,
    plugin_skills_dir: Path,
    *,
    arjun_repo_dir: Path | None = None,
    dry_run: bool = False,
) -> int:
    if not repo_skills_dir.is_dir():
        raise FileNotFoundError(f"Skills source directory not found: {repo_skills_dir}")
    skill_dirs = sorted(
        d
        for d in repo_skills_dir.iterdir()
        if d.is_dir() and not d.is_symlink() and (d / "SKILL.md").is_file()
    )
    if not skill_dirs:
        raise ValueError(
            f"No valid skills (*/SKILL.md) found in {repo_skills_dir}; "
            "refusing to wipe plugin skills."
        )

    el4_names = {d.name for d in skill_dirs}
    for src in skill_dirs:
        validate_no_escaping_symlinks(src, repo_skills_dir)

    if dry_run:
        curated_count = 2 if arjun_repo_dir is not None else 0
        return len(skill_dirs) + curated_count

    plugin_skills_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = plugin_skills_dir.parent / f".skills.staging.{os.getpid()}"
    backup = plugin_skills_dir.parent / f".skills.prev.{os.getpid()}"
    for scratch in (staging, backup):
        if scratch.exists() or scratch.is_symlink():
            if scratch.is_dir() and not scratch.is_symlink():
                shutil.rmtree(scratch)
            else:
                scratch.unlink()

    swapped = False
    had_backup = False
    total_count = len(skill_dirs)
    try:
        staging.mkdir(parents=True)
        for src in skill_dirs:
            shutil.copytree(
                src,
                staging / src.name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
            )

        if arjun_repo_dir is not None:
            curated_names = compile_curated_skills(arjun_repo_dir, staging)
            collisions = sorted(set(curated_names) & el4_names)
            if collisions:
                raise ValueError(f"Curated skills collide with EL4CTEO skills: {collisions}")
            total_count += len(curated_names)

        if plugin_skills_dir.is_symlink():
            plugin_skills_dir.unlink()
        elif plugin_skills_dir.exists():
            plugin_skills_dir.rename(backup)
            had_backup = True
        staging.rename(plugin_skills_dir)
        swapped = True
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if not swapped and had_backup and not plugin_skills_dir.exists() and backup.exists():
            backup.rename(plugin_skills_dir)
        raise

    if had_backup and backup.exists():
        shutil.rmtree(backup, ignore_errors=True)

    return total_count


def enable_addon_in_blender(
    blender_exe: Path,
    run_cmd: RunCmd,
) -> tuple[bool, str]:
    env = {**os.environ, "BLENDERMCP_NO_UPDATE_CHECK": "1"}
    rc, out = run_cmd(
        [
            str(blender_exe),
            "--background",
            "--python-exit-code",
            "1",
            "--python-expr",
            _ENABLE_ADDON_EXPR,
            "--",
            "blender_mcp",
        ],
        env=env,
    )
    if rc != 0:
        return False, f"Blender exited {rc}: {out[-300:] if out else 'no output'}"
    for line in out.splitlines():
        if line.startswith("BLENDER_AGY_ENABLE "):
            try:
                payload = json.loads(line[len("BLENDER_AGY_ENABLE ") :])
            except json.JSONDecodeError:
                return False, "Malformed JSON result from Blender enable script"
            if payload.get("already"):
                already = payload["already"]
                label = ", ".join(already) if isinstance(already, list) else "blender_mcp"
                return True, f"already enabled ({label})"
            if payload.get("enabled"):
                return True, "enabled and saved preferences"
            return False, payload.get("error") or "unknown error"
    return False, f"Blender exited 0 without status marker: {out[-300:] if out else 'no output'}"


def _pull_or_clone_repo(
    repo_dir: Path,
    repo_url: str,
    run_cmd: RunCmd,
) -> tuple[bool, str]:
    if (repo_dir / ".git").exists():
        rc, out = run_cmd(["git", "-C", str(repo_dir), "pull", "--ff-only"])
        if rc != 0:
            return False, f"`git pull --ff-only` failed in {repo_dir}:\n{out}"
    else:
        repo_dir.parent.mkdir(parents=True, exist_ok=True)
        rc, out = run_cmd(["git", "clone", "--depth", "1", repo_url, str(repo_dir)])
        if rc != 0:
            return False, f"`git clone` failed for {repo_url}:\n{out}"
    rc_sha, sha_out = run_cmd(["git", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"])
    sha = sha_out.strip() if rc_sha == 0 and sha_out.strip() else "unknown"
    return True, sha


def run_update(
    cfg: UpdateConfig,
    *,
    dry_run: bool = False,
    version_probe: Callable[[Path], tuple[int, int, int] | None] = probe_blender_version,
    is_blender_running: Callable[[], bool] = default_is_blender_running,
    run_cmd: RunCmd = default_run_cmd,
) -> int:
    prefix = "[DRY-RUN] " if dry_run else ""
    print(f"=== Blender Studio Updater ({'dry-run' if dry_run else 'live'}) ===")

    # 1. Resolve newest installed Blender (fail-closed before touching disk)
    newest = select_newest_blender(cfg.blender_candidates, version_probe=version_probe)
    if newest is None:
        print(
            "ERROR: No working Blender executable found. Aborting without changes.",
            file=sys.stderr,
        )
        return 1
    blender_exe, (major, minor, patch) = newest
    ver_dir = f"{major}.{minor}"
    addons_dir = cfg.blender_support_dir / ver_dir / "scripts" / "addons"
    running = is_blender_running()
    print(f"1. Newest Blender: {major}.{minor}.{patch} ({blender_exe})")

    # 2. Refresh mcp-for-blender & install addon into newest Blender FIRST
    mcp_env = {
        **os.environ,
        "UV_PYTHON_PREFERENCE": "only-managed",
        "BLENDERMCP_ADDONS_DIR": str(addons_dir),
        "BLENDERMCP_NO_UPDATE_CHECK": "1",
    }
    mcp_env.pop("BLENDER_USER_ADDONS", None)

    if dry_run:
        print(f"2. {prefix}Would refresh {MCP_PACKAGE} via uvx & install addon into {addons_dir}")
        baks = clean_addon_backups(addons_dir, dry_run=True)
        if baks:
            print(f"   {prefix}Would delete MCP addon backups: {', '.join(p.name for p in baks)}")
    else:
        addons_dir.mkdir(parents=True, exist_ok=True)
        rc, out = run_cmd(
            [
                str(cfg.uvx_bin),
                "--python",
                cfg.python_pin,
                "--refresh-package",
                MCP_PACKAGE,
                MCP_PACKAGE,
                "install-addon",
                "--addons-dir",
                str(addons_dir),
            ],
            env=mcp_env,
        )
        if rc != 0:
            print(f"ERROR: `{MCP_PACKAGE} install-addon` failed:\n{out}", file=sys.stderr)
            return 1

        addon_file = addons_dir / "blender_mcp.py"
        if addon_file.is_symlink() or not addon_file.is_file() or addon_file.stat().st_size == 0:
            print(
                f"ERROR: Expected non-empty addon at {addon_file} after install-addon.",
                file=sys.stderr,
            )
            return 1

        baks = clean_addon_backups(addons_dir, dry_run=False)
        addon_ver = read_addon_version(addon_file)
        bak_note = f" (cleaned {len(baks)} MCP .bak)" if baks else ""
        print(
            f"2. Refreshed {MCP_PACKAGE} + installed addon v{addon_ver} -> {addons_dir}{bak_note}"
        )

    # 3. Prune older Blender version dirs ONLY after install succeeded & when Blender is closed
    if not cfg.prune_old_blender:
        print("3. Preserving older Blender config dirs (--keep-old-blender).")
    elif dry_run:
        old_dirs = prune_old_blender_versions(cfg.blender_support_dir, (major, minor), dry_run=True)
        if running and old_dirs:
            print(
                f"3. {prefix}Blender is running -> would skip pruning older dirs: "
                f"{', '.join(p.name for p in old_dirs)}"
            )
        elif old_dirs:
            print(
                f"3. {prefix}Would remove older Blender config dirs: "
                f"{', '.join(p.name for p in old_dirs)}"
            )
        else:
            print("3. No older Blender config dirs found.")
    elif running:
        old_dirs = prune_old_blender_versions(cfg.blender_support_dir, (major, minor), dry_run=True)
        if old_dirs:
            print(
                f"3. Blender is running; deferred pruning older config dirs "
                f"({', '.join(p.name for p in old_dirs)}). "
                "Quit Blender and re-run `update-blender-agy`."
            )
        else:
            print("3. No older Blender config dirs found.")
    else:
        old_dirs = prune_old_blender_versions(
            cfg.blender_support_dir, (major, minor), dry_run=False
        )
        if old_dirs:
            print(f"3. Removed older Blender config dirs: {', '.join(p.name for p in old_dirs)}")
        else:
            print("3. No older Blender config dirs found.")

    # 4. Enable addon headlessly if Blender is not running
    if dry_run:
        if running:
            print("4. [DRY-RUN] Blender is running -> would skip headless enable.")
        else:
            print(
                f"4. [DRY-RUN] Would verify/enable blender_mcp headlessly "
                f"in Blender {major}.{minor}.{patch}."
            )
    elif running:
        print(
            "4. Blender is currently running; skipped headless enable. "
            "Restart Blender (or toggle 'MCP for Blender' in Preferences -> Add-ons)."
        )
    else:
        ok, msg = enable_addon_in_blender(blender_exe, run_cmd)
        if not ok:
            print(f"ERROR: Failed to enable blender_mcp addon in Blender: {msg}", file=sys.stderr)
            return 1
        print(f"4. Blender {major}.{minor}.{patch} addon status: {msg}")

    # 5. Update EL4CTEO/blender-skills (+ curated arjun988/blender-skills) & atomic sync
    repo_skills = cfg.skills_repo_dir / "skills"
    plugin_skills = cfg.plugin_dir / "skills"
    arjun_target = cfg.arjun_repo_dir if cfg.include_arjun else None

    if dry_run:
        if (cfg.skills_repo_dir / ".git").exists():
            print(f"5. [DRY-RUN] Would run `git -C {cfg.skills_repo_dir} pull --ff-only`")
        else:
            print(f"5. [DRY-RUN] Would clone {EL4_SKILLS_REPO_URL} -> {cfg.skills_repo_dir}")
        if arjun_target is not None:
            if (arjun_target / ".git").exists():
                print(f"   [DRY-RUN] Would run `git -C {arjun_target} pull --ff-only`")
            else:
                print(f"   [DRY-RUN] Would clone {ARJUN_SKILLS_REPO_URL} -> {arjun_target}")
        if repo_skills.is_dir():
            count = sync_skills(
                repo_skills, plugin_skills, arjun_repo_dir=arjun_target, dry_run=True
            )
            print(f"   [DRY-RUN] Would sync {count} skills -> {plugin_skills}")
    else:
        ok_el4, el4_info = _pull_or_clone_repo(cfg.skills_repo_dir, EL4_SKILLS_REPO_URL, run_cmd)
        if not ok_el4:
            print(f"ERROR: {el4_info}", file=sys.stderr)
            return 1

        arjun_note = ""
        if arjun_target is not None:
            ok_arjun, arjun_info = _pull_or_clone_repo(arjun_target, ARJUN_SKILLS_REPO_URL, run_cmd)
            if not ok_arjun:
                print(f"ERROR: {arjun_info}", file=sys.stderr)
                return 1
            arjun_note = f" + curated arjun988 ({arjun_info})"

        try:
            count = sync_skills(
                repo_skills,
                plugin_skills,
                arjun_repo_dir=arjun_target,
                dry_run=False,
            )
        except (OSError, ValueError) as exc:
            print(f"ERROR: Failed to sync skills: {exc}", file=sys.stderr)
            return 1
        print(f"5. Synced {count} skills from EL4CTEO ({el4_info}){arjun_note} -> {plugin_skills}")

    # 6. Bootstrap / refresh Antigravity plugin shell (dynamic uvx path, rules, manifest, logo)
    if dry_run:
        shell_files = bootstrap_plugin_shell(
            cfg.plugin_dir,
            uvx_bin=cfg.uvx_bin,
            python_pin=cfg.python_pin,
            include_arjun=cfg.include_arjun,
            dry_run=True,
        )
        print(
            f"6. [DRY-RUN] Would bootstrap/refresh {len(shell_files)} plugin shell files "
            f"in {cfg.plugin_dir} (uvx={cfg.uvx_bin})"
        )
    else:
        shell_files = bootstrap_plugin_shell(
            cfg.plugin_dir,
            uvx_bin=cfg.uvx_bin,
            python_pin=cfg.python_pin,
            include_arjun=cfg.include_arjun,
            dry_run=False,
        )
        print(
            f"6. Bootstrapped/refreshed {len(shell_files)} plugin shell files "
            f"in {cfg.plugin_dir} (uvx={cfg.uvx_bin})"
        )

    # 7. Validate Antigravity plugin & headless runner (--which and --list)
    runner = plugin_skills / "blender-core" / "scripts" / "run_in_blender.py"
    if dry_run:
        if cfg.skip_validate:
            print("7. [DRY-RUN] Would skip `agy plugin validate --strict` (--skip-validate)")
        else:
            print(
                f"7. [DRY-RUN] Would validate plugin via "
                f"`{cfg.agy_bin} plugin validate --strict {cfg.plugin_dir}`"
            )
        print(f"   [DRY-RUN] Would verify headless runner `{runner}` (--which and --list)")
        print("=== Dry-run complete (zero files modified) ===")
        return 0

    if cfg.skip_validate:
        print("7. Skipped `agy plugin validate --strict` (--skip-validate).")
    else:
        rc, out = run_cmd([str(cfg.agy_bin), "plugin", "validate", "--strict", str(cfg.plugin_dir)])
        if rc != 0:
            print(f"ERROR: Plugin validation failed:\n{out}", file=sys.stderr)
            return 1
        print("7. Antigravity plugin validation: PASS (strict)")

    if not runner.is_file():
        print(f"ERROR: Expected headless runner at {runner} after skill sync.", file=sys.stderr)
        return 1

    rc, which_out = run_cmd([sys.executable, str(runner), "--which"])
    if rc != 0:
        print(f"ERROR: Headless runner `--which` failed:\n{which_out}", file=sys.stderr)
        return 1
    resolved_which = which_out.strip()
    if resolved_which and os.path.realpath(resolved_which) != os.path.realpath(str(blender_exe)):
        print(
            f"   WARNING: Headless runner resolved {resolved_which} (expected {blender_exe}); "
            "set BLENDER_EXE if needed."
        )
    else:
        print(f"   Headless runner resolved: {resolved_which}")

    rc, list_out = run_cmd([sys.executable, str(runner), "--list"])
    if rc != 0:
        print(f"ERROR: Headless runner `--list` failed:\n{list_out}", file=sys.stderr)
        return 1
    try:
        list_data = json.loads(list_out)
        tool_count = len(list_data.get("tools", {})) if isinstance(list_data, dict) else 0
    except json.JSONDecodeError:
        tool_count = 0
    if tool_count == 0:
        print(
            f"ERROR: Headless runner `--list` returned no tools:\n{list_out[:300]}",
            file=sys.stderr,
        )
        return 1
    print(f"   Headless tools discovered: {tool_count}")

    print("=== All Blender Studio components are up to date ===")
    return 0
