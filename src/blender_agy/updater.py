"""Core fail-closed updater pipeline for Antigravity's `blender-studio` plugin."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from blender_agy.curated import (
    ARJUN_SKILLS_REPO_URL,
    compile_curated_skills,
    is_reparse_or_symlink,
    validate_arjun_repo,
    validate_no_escaping_symlinks,
)
from blender_agy.platform_env import (
    default_blender_support_dir,
    default_data_dir,
    default_is_blender_running,
    default_plugin_dir,
    detect_env_warnings,
    discover_blender_candidates,
    probe_blender_addons_dir,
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


class CmdResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str = ""

    @property
    def combined(self) -> str:
        return "\n".join(part for part in (self.stdout.strip(), self.stderr.strip()) if part)


RunCmd = Callable[..., CmdResult]


def _normalize_override_path(
    raw: str | Path,
    flag_name: str,
    *,
    forbid_root_or_file: bool = False,
) -> Path:
    text = str(raw).strip()
    if not text:
        raise ValueError(f"{flag_name} must not be empty or whitespace.")
    if "\x00" in text:
        raise ValueError(f"{flag_name} must not contain NUL bytes.")
    normalized = Path(os.path.abspath(str(Path(text).expanduser())))
    if forbid_root_or_file:
        if normalized.parent == normalized:
            raise ValueError(f"{flag_name} must not point to a filesystem root: {normalized}")
        if normalized.exists() and normalized.is_file():
            raise ValueError(f"{flag_name} points to an existing regular file: {normalized}")
    return normalized


@dataclass
class UpdateConfig:
    blender_support_dir: Path
    skills_repo_dir: Path
    arjun_repo_dir: Path
    plugin_dir: Path
    uvx_bin: Path | None
    agy_bin: Path | None
    git_bin: Path | None = None
    blender_candidates: list[Path] = field(default_factory=discover_blender_candidates)
    python_pin: str = PYTHON_PIN
    prune_old_blender: bool = True
    include_arjun: bool = True
    skip_validate: bool = False
    require_validate: bool = False

    @classmethod
    def default(
        cls,
        *,
        prune_old_blender: bool = True,
        include_arjun: bool = True,
        skip_validate: bool = False,
        require_validate: bool = False,
        blender_exe: str | Path | None = None,
        plugin_dir: str | Path | None = None,
    ) -> UpdateConfig:
        data_dir = default_data_dir()
        candidates = (
            [_normalize_override_path(blender_exe, "--blender-exe")]
            if blender_exe is not None
            else discover_blender_candidates()
        )
        resolved_plugin_dir = (
            _normalize_override_path(plugin_dir, "--plugin-dir", forbid_root_or_file=True)
            if plugin_dir is not None
            else default_plugin_dir()
        )
        return cls(
            blender_support_dir=default_blender_support_dir(),
            skills_repo_dir=data_dir / "blender-skills",
            arjun_repo_dir=data_dir / "arjun988-blender-skills",
            plugin_dir=resolved_plugin_dir,
            uvx_bin=resolve_executable("uvx"),
            agy_bin=resolve_executable("agy"),
            git_bin=resolve_executable("git"),
            blender_candidates=candidates,
            prune_old_blender=prune_old_blender,
            include_arjun=include_arjun,
            skip_validate=skip_validate,
            require_validate=require_validate,
        )


def default_run_cmd(
    cmd: Sequence[str],
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> CmdResult:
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
        return CmdResult(1, "", str(exc))
    return CmdResult(proc.returncode, proc.stdout, proc.stderr)


def prune_old_blender_versions(
    blender_support_dir: Path,
    keep_major_minor: tuple[int, int],
    dry_run: bool = False,
) -> list[Path]:
    if not blender_support_dir.is_dir():
        return []
    targets: list[Path] = []
    for entry in sorted(blender_support_dir.iterdir()):
        if not entry.is_dir() or is_reparse_or_symlink(entry):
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
    if is_reparse_or_symlink(path) or not path.is_file():
        return False
    if path.name == "blender_mcp.py.bak":
        return True
    if not path.name.endswith(".py.bak"):
        return False
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    return _MCP_ADDON_NAME_RE.search(head) is not None


def clean_addon_backups(addons_dir: Path, dry_run: bool = False) -> list[Path]:
    if not addons_dir.is_dir():
        return []
    addon_file = addons_dir / "blender_mcp.py"
    if (
        is_reparse_or_symlink(addon_file)
        or not addon_file.is_file()
        or addon_file.stat().st_size == 0
    ):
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


def _remove_path(path: Path) -> None:
    if is_reparse_or_symlink(path) or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def sync_skills(
    repo_skills_dir: Path,
    plugin_skills_dir: Path,
    *,
    skills_repo_root: Path | None = None,
    arjun_repo_dir: Path | None = None,
    dry_run: bool = False,
) -> int:
    if not repo_skills_dir.exists() and not is_reparse_or_symlink(repo_skills_dir):
        raise FileNotFoundError(f"Skills source directory not found: {repo_skills_dir}")
    allowed_root = skills_repo_root if skills_repo_root is not None else repo_skills_dir
    validate_no_escaping_symlinks(repo_skills_dir, allowed_root)
    if not repo_skills_dir.is_dir():
        raise FileNotFoundError(f"Skills source directory not found: {repo_skills_dir}")

    skill_dirs = sorted(
        d
        for d in repo_skills_dir.iterdir()
        if d.is_dir() and not is_reparse_or_symlink(d) and (d / "SKILL.md").is_file()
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
        if arjun_repo_dir is not None and arjun_repo_dir.exists():
            validate_arjun_repo(arjun_repo_dir)
        curated_count = 2 if arjun_repo_dir is not None else 0
        return len(skill_dirs) + curated_count

    plugin_skills_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = plugin_skills_dir.parent / f".skills.staging.{os.getpid()}"
    backup = plugin_skills_dir.parent / f".skills.prev.{os.getpid()}"
    for scratch in (staging, backup):
        if scratch.exists() or is_reparse_or_symlink(scratch):
            _remove_path(scratch)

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

        if is_reparse_or_symlink(plugin_skills_dir):
            plugin_skills_dir.unlink()
        elif plugin_skills_dir.exists():
            plugin_skills_dir.rename(backup)
            had_backup = True
        staging.rename(plugin_skills_dir)
        swapped = True
    except BaseException:
        # Restore backup FIRST to minimize window where plugin_skills_dir is absent
        if not swapped and had_backup and not plugin_skills_dir.exists() and backup.exists():
            backup.rename(plugin_skills_dir)
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise

    if had_backup and (backup.exists() or is_reparse_or_symlink(backup)):
        with contextlib.suppress(OSError):
            _remove_path(backup)

    return total_count


def enable_addon_in_blender(
    blender_exe: Path,
    run_cmd: RunCmd,
) -> tuple[bool, str]:
    env = {**os.environ, "BLENDERMCP_NO_UPDATE_CHECK": "1"}
    env.pop("BLENDER_USER_ADDONS", None)
    res = run_cmd(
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
    if res.returncode != 0:
        detail = res.combined[-300:] if res.combined else "no output"
        return False, f"Blender exited {res.returncode}: {detail}"
    for line in res.stdout.splitlines():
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
    detail = res.combined[-300:] if res.combined else "no output"
    return False, f"Blender exited 0 without status marker: {detail}"


def _pull_or_clone_repo(
    repo_dir: Path,
    repo_url: str,
    git_bin: Path,
    run_cmd: RunCmd,
) -> tuple[bool, str]:
    git = str(git_bin)
    if (repo_dir / ".git").exists():
        # Fetch remote default branch (HEAD) explicitly so detached HEAD on multi-branch
        # clones never resets to an arbitrary alphabetical branch in FETCH_HEAD.
        res = run_cmd([git, "-C", str(repo_dir), "fetch", "--depth", "1", "origin", "HEAD"])
        if res.returncode != 0:
            return False, f"`git fetch` failed in {repo_dir}:\n{res.combined}"
        res_reset = run_cmd([git, "-C", str(repo_dir), "reset", "--hard", "FETCH_HEAD"])
        if res_reset.returncode != 0:
            return (
                False,
                f"`git reset --hard FETCH_HEAD` failed in {repo_dir}:\n{res_reset.combined}",
            )
    else:
        if repo_dir.exists():
            # Clean leftover empty directory from an interrupted clone
            if repo_dir.is_dir() and not any(repo_dir.iterdir()):
                repo_dir.rmdir()
            else:
                return False, (
                    f"Existing non-git path at {repo_dir}; remove it or set a clean data directory."
                )
        repo_dir.parent.mkdir(parents=True, exist_ok=True)
        res = run_cmd([git, "clone", "--depth", "1", repo_url, str(repo_dir)])
        if res.returncode != 0:
            return False, f"`git clone` failed for {repo_url}:\n{res.combined}"
    res_sha = run_cmd([git, "-C", str(repo_dir), "rev-parse", "--short", "HEAD"])
    sha = (
        res_sha.stdout.strip() if res_sha.returncode == 0 and res_sha.stdout.strip() else "unknown"
    )
    return True, sha


def _is_recognized_support_root(support_dir: Path, fallback: Path) -> bool:
    norm_support = os.path.normcase(os.path.abspath(str(support_dir)))
    norm_fallback = os.path.normcase(os.path.abspath(str(fallback)))
    if norm_support == norm_fallback:
        return True
    parts = [p.lower() for p in support_dir.parts]
    if len(parts) >= 2 and parts[-2:] == [".config", "blender"]:
        return True
    return len(parts) >= 5 and parts[-5:] == [
        ".var",
        "app",
        "org.blender.blender",
        "config",
        "blender",
    ]


def derive_support_dir(
    addons_dir: Path,
    expected_ver_dir: str,
    fallback: Path,
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[Path, bool]:
    """Return `(support_dir, can_prune)` inferred from a probed Blender scripts/addons path.

    Refuses to enable pruning when `BLENDER_USER_SCRIPTS`/`BLENDER_USER_RESOURCES` is set or when
    the inferred parent is not `fallback` or a recognized standard/Snap/Flatpak support root.
    """
    environ = os.environ if env is None else env
    if (environ.get("BLENDER_USER_SCRIPTS") or "").strip() or (
        environ.get("BLENDER_USER_RESOURCES") or ""
    ).strip():
        return fallback, False
    if (
        addons_dir.name == "addons"
        and addons_dir.parent.name == "scripts"
        and addons_dir.parent.parent.name == expected_ver_dir
    ):
        support_dir = addons_dir.parent.parent.parent
        if _is_recognized_support_root(support_dir, fallback):
            return support_dir, True
    return fallback, False


def _preflight_tools(cfg: UpdateConfig) -> tuple[Path, Path, Path | None] | str:
    if cfg.uvx_bin is None:
        return "ERROR: `uvx` not found on PATH, ~/.local/bin, or ~/.cargo/bin. Install uv first."
    if cfg.git_bin is None:
        return "ERROR: `git` not found on PATH. Install git first."
    if cfg.require_validate and cfg.agy_bin is None:
        return (
            "ERROR: `agy` CLI not found on PATH, ~/.local/bin, or ~/.cargo/bin "
            "(--require-validate was specified). Install Antigravity CLI first."
        )
    return cfg.uvx_bin, cfg.git_bin, cfg.agy_bin


def run_update(
    cfg: UpdateConfig,
    *,
    dry_run: bool = False,
    version_probe: Callable[[Path], tuple[int, int, int] | None] = probe_blender_version,
    addons_dir_probe: Callable[[Path], Path | None] = probe_blender_addons_dir,
    is_blender_running: Callable[[], bool] = default_is_blender_running,
    env_warnings: Callable[[], list[str]] = detect_env_warnings,
    run_cmd: RunCmd = default_run_cmd,
) -> int:
    prefix = "[DRY-RUN] " if dry_run else ""
    print(f"=== Blender Studio Updater ({'dry-run' if dry_run else 'live'}) ===")

    for warning in env_warnings():
        print(f"WARNING: {warning}")

    # 0. Pre-flight required CLI tools BEFORE touching disk
    preflight = _preflight_tools(cfg)
    if isinstance(preflight, str):
        print(preflight, file=sys.stderr)
        return 1
    uvx_bin, git_bin, agy_bin = preflight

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
    probed_addons = addons_dir_probe(blender_exe)
    if probed_addons is not None:
        addons_dir = probed_addons
        addons_source = " (probed from Blender)"
        effective_support_dir, can_prune = derive_support_dir(
            addons_dir, ver_dir, cfg.blender_support_dir
        )
        prune_skip_reason = "Portable/custom Blender scripts layout detected"
    else:
        addons_dir = cfg.blender_support_dir / ver_dir / "scripts" / "addons"
        addons_source = " (default fallback)"
        effective_support_dir = cfg.blender_support_dir
        can_prune = False
        prune_skip_reason = "Could not probe Blender's active scripts dir"
    print(f"1. Newest Blender: {major}.{minor}.{patch} ({blender_exe}){addons_source}")
    if probed_addons is None:
        print(
            "   WARNING: Could not probe Blender's active scripts dir; falling back to default OS "
            "addons path and skipping older version pruning."
        )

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
        try:
            addons_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(f"ERROR: Could not create addons directory {addons_dir}: {exc}", file=sys.stderr)
            return 1

        res = run_cmd(
            [
                str(uvx_bin),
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
        if res.returncode != 0:
            print(f"ERROR: `{MCP_PACKAGE} install-addon` failed:\n{res.combined}", file=sys.stderr)
            return 1

        addon_file = addons_dir / "blender_mcp.py"
        if (
            is_reparse_or_symlink(addon_file)
            or not addon_file.is_file()
            or addon_file.stat().st_size == 0
        ):
            print(
                f"ERROR: Expected non-empty addon at {addon_file} after install-addon.",
                file=sys.stderr,
            )
            return 1

        try:
            baks = clean_addon_backups(addons_dir, dry_run=False)
        except OSError as exc:
            print(
                f"ERROR: Failed cleaning MCP addon backups in {addons_dir}: {exc}", file=sys.stderr
            )
            return 1
        addon_ver = read_addon_version(addon_file)
        bak_note = f" (cleaned {len(baks)} MCP .bak)" if baks else ""
        print(
            f"2. Refreshed {MCP_PACKAGE} + installed addon v{addon_ver} -> {addons_dir}{bak_note}"
        )

    # Re-check running state right after Step 2 to avoid TOCTOU across slow uvx downloads
    running = is_blender_running()

    # 3. Prune older Blender version dirs ONLY after install succeeded & when Blender is closed
    if not cfg.prune_old_blender:
        print("3. Preserving older Blender config dirs (--keep-old-blender).")
    elif not can_prune:
        print(f"3. {prune_skip_reason}; skipping older version pruning.")
    elif dry_run:
        old_dirs = prune_old_blender_versions(effective_support_dir, (major, minor), dry_run=True)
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
        old_dirs = prune_old_blender_versions(effective_support_dir, (major, minor), dry_run=True)
        if old_dirs:
            print(
                f"3. Blender is running; deferred pruning older config dirs "
                f"({', '.join(p.name for p in old_dirs)}). "
                "Quit Blender and re-run `update-blender-agy`."
            )
        else:
            print("3. No older Blender config dirs found.")
    else:
        try:
            old_dirs = prune_old_blender_versions(
                effective_support_dir, (major, minor), dry_run=False
            )
        except OSError as exc:
            print(f"ERROR: Failed removing older Blender config dirs: {exc}", file=sys.stderr)
            return 1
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
            print(f"5. [DRY-RUN] Would fetch & reset {cfg.skills_repo_dir}")
        else:
            print(f"5. [DRY-RUN] Would clone {EL4_SKILLS_REPO_URL} -> {cfg.skills_repo_dir}")
        if arjun_target is not None:
            if (arjun_target / ".git").exists():
                print(f"   [DRY-RUN] Would fetch & reset {arjun_target}")
            else:
                print(f"   [DRY-RUN] Would clone {ARJUN_SKILLS_REPO_URL} -> {arjun_target}")
        if repo_skills.exists() or is_reparse_or_symlink(repo_skills):
            try:
                count = sync_skills(
                    repo_skills,
                    plugin_skills,
                    skills_repo_root=cfg.skills_repo_dir,
                    arjun_repo_dir=arjun_target,
                    dry_run=True,
                )
            except (OSError, ValueError) as exc:
                print(f"ERROR: Dry-run skill check failed: {exc}", file=sys.stderr)
                return 1
            print(f"   [DRY-RUN] Would sync {count} skills -> {plugin_skills}")
    else:
        ok_el4, el4_info = _pull_or_clone_repo(
            cfg.skills_repo_dir, EL4_SKILLS_REPO_URL, git_bin, run_cmd
        )
        if not ok_el4:
            print(f"ERROR: {el4_info}", file=sys.stderr)
            return 1

        arjun_note = ""
        if arjun_target is not None:
            ok_arjun, arjun_info = _pull_or_clone_repo(
                arjun_target, ARJUN_SKILLS_REPO_URL, git_bin, run_cmd
            )
            if not ok_arjun:
                print(f"ERROR: {arjun_info}", file=sys.stderr)
                return 1
            arjun_note = f" + curated arjun988 ({arjun_info})"

        try:
            count = sync_skills(
                repo_skills,
                plugin_skills,
                skills_repo_root=cfg.skills_repo_dir,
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
            uvx_bin=uvx_bin,
            python_pin=cfg.python_pin,
            include_arjun=cfg.include_arjun,
            dry_run=True,
        )
        print(
            f"6. [DRY-RUN] Would bootstrap/refresh {len(shell_files)} plugin shell files "
            f"in {cfg.plugin_dir} (uvx={uvx_bin})"
        )
    else:
        try:
            shell_files = bootstrap_plugin_shell(
                cfg.plugin_dir,
                uvx_bin=uvx_bin,
                python_pin=cfg.python_pin,
                include_arjun=cfg.include_arjun,
                dry_run=False,
            )
        except OSError as exc:
            print(f"ERROR: Failed writing plugin shell in {cfg.plugin_dir}: {exc}", file=sys.stderr)
            return 1
        print(
            f"6. Bootstrapped/refreshed {len(shell_files)} plugin shell files "
            f"in {cfg.plugin_dir} (uvx={uvx_bin})"
        )

    # 7. Validate Antigravity plugin & headless runner (--which and --list)
    runner = plugin_skills / "blender-core" / "scripts" / "run_in_blender.py"
    if dry_run:
        if cfg.skip_validate:
            print("7. [DRY-RUN] Would skip `agy plugin validate --strict` (--skip-validate)")
        elif agy_bin is None:
            print(
                "7. [DRY-RUN] WARNING: agy CLI not found; would skip plugin validation "
                "(pass `--require-validate` to enforce)."
            )
        else:
            print(
                f"7. [DRY-RUN] Would validate plugin via "
                f"`{agy_bin} plugin validate --strict {cfg.plugin_dir}`"
            )
        print(f"   [DRY-RUN] Would verify headless runner `{runner}` (--which and --list)")
        print("=== Dry-run complete (zero files modified) ===")
        return 0

    if cfg.skip_validate:
        print("7. Skipped `agy plugin validate --strict` (--skip-validate).")
    elif agy_bin is None:
        print(
            "7. WARNING: agy CLI not found on PATH; skipping plugin validation "
            "(install agy CLI or pass --require-validate to enforce)."
        )
    else:
        res_val = run_cmd([str(agy_bin), "plugin", "validate", "--strict", str(cfg.plugin_dir)])
        if res_val.returncode != 0:
            print(f"ERROR: Plugin validation failed:\n{res_val.combined}", file=sys.stderr)
            return 1
        print("7. Antigravity plugin validation: PASS (strict)")

    if not runner.is_file():
        print(f"ERROR: Expected headless runner at {runner} after skill sync.", file=sys.stderr)
        return 1

    res_which = run_cmd([sys.executable, str(runner), "--which"])
    if res_which.returncode != 0:
        print(
            f"ERROR: Headless runner `--which` failed (set BLENDER_EXE={blender_exe} if using a "
            f"portable/custom Blender):\n{res_which.combined}",
            file=sys.stderr,
        )
        return 1
    resolved_which = res_which.stdout.strip()
    if not resolved_which:
        print("ERROR: Headless runner `--which` returned empty output.", file=sys.stderr)
        return 1
    if os.path.normcase(os.path.realpath(resolved_which)) != os.path.normcase(
        os.path.realpath(str(blender_exe))
    ):
        print(
            f"   WARNING: Headless runner resolved {resolved_which} (expected {blender_exe}); "
            "set BLENDER_EXE if needed."
        )
    else:
        print(f"   Headless runner resolved: {resolved_which}")

    res_list = run_cmd([sys.executable, str(runner), "--list"])
    if res_list.returncode != 0:
        print(f"ERROR: Headless runner `--list` failed:\n{res_list.combined}", file=sys.stderr)
        return 1
    try:
        list_data = json.loads(res_list.stdout)
        tool_count = len(list_data.get("tools", {})) if isinstance(list_data, dict) else 0
    except json.JSONDecodeError:
        tool_count = 0
    if tool_count == 0:
        print(
            f"ERROR: Headless runner `--list` returned no tools:\n{res_list.combined[:300]}",
            file=sys.stderr,
        )
        return 1
    print(f"   Headless tools discovered: {tool_count}")

    print("=== All Blender Studio components are up to date ===")
    return 0
