"""Cross-platform OS paths, Blender discovery, and running-process checks."""

from __future__ import annotations

import glob
import json
import os
import platform
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

_BLENDER_VER_RE = re.compile(r"Blender\s+(\d+)\.(\d+)(?:\.(\d+))?")
_PROBE_SCRIPTS_EXPR = (
    'import json, bpy; print("BLENDER_AGY_SCRIPTS " + '
    'json.dumps({"scripts": bpy.utils.user_resource("SCRIPTS")}))'
)


def current_system() -> str:
    return platform.system()


def default_blender_support_dir(
    *,
    system: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    sys_name = system or current_system()
    user_home = home or Path.home()
    environ = os.environ if env is None else env

    if sys_name == "Darwin":
        return user_home / "Library" / "Application Support" / "Blender"
    if sys_name == "Windows":
        appdata = (environ.get("APPDATA") or "").strip()
        base = Path(appdata) if appdata else user_home / "AppData" / "Roaming"
        return base / "Blender Foundation" / "Blender"
    xdg_config = (environ.get("XDG_CONFIG_HOME") or "").strip()
    base = Path(xdg_config) if xdg_config else user_home / ".config"
    return base / "blender"


def default_data_dir(
    *,
    system: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    sys_name = system or current_system()
    user_home = home or Path.home()
    environ = os.environ if env is None else env

    if sys_name == "Windows":
        local_appdata = (environ.get("LOCALAPPDATA") or "").strip()
        base = Path(local_appdata) if local_appdata else user_home / "AppData" / "Local"
        return base / "blender-studio"
    xdg_data = (environ.get("XDG_DATA_HOME") or "").strip()
    base = Path(xdg_data) if xdg_data else user_home / ".local" / "share"
    return base / "blender-studio"


def default_plugin_dir(*, home: Path | None = None) -> Path:
    user_home = home or Path.home()
    return user_home / ".gemini" / "config" / "plugins" / "blender-studio"


def _sanitized_path_dirs(environ: Mapping[str, str], *, sys_name: str) -> list[Path]:
    raw = environ.get("PATH") or ""
    sep = ";" if sys_name == "Windows" else os.pathsep
    dirs: list[Path] = []
    for item in raw.split(sep):
        cleaned = item.strip().strip('"').strip()
        if not cleaned or cleaned in (".", "./", ".\\"):
            continue
        p = Path(cleaned)
        # Accept POSIX absolute paths and Windows drive/UNC paths across host OSes
        is_win_abs = sys_name == "Windows" and (
            (len(cleaned) >= 3 and cleaned[1] == ":" and cleaned[2] in ("\\", "/"))
            or cleaned.startswith("\\\\")
        )
        if p.is_absolute() or is_win_abs:
            dirs.append(p)
    return dirs


def _candidate_names(name: str, *, sys_name: str, environ: Mapping[str, str]) -> tuple[str, ...]:
    if sys_name != "Windows":
        return (name,)
    if Path(name).suffix:
        return (name,)
    raw_exts = environ.get("PATHEXT") or ".EXE;.CMD;.BAT;.COM"
    exts = [e.strip().lower() for e in raw_exts.split(";") if e.strip().startswith(".")]
    if not exts:
        exts = [".exe", ".cmd", ".bat", ".com"]
    return tuple(f"{name}{ext}" for ext in exts)


def resolve_executable(
    name: str,
    *,
    system: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path | None:
    """Resolve an executable to an absolute path (preserving symlink argv[0]), or None.

    Iterates sanitized absolute PATH entries directly (never searching CWD implicitly on Windows),
    then falls back to `~/.local/bin` and `~/.cargo/bin`.
    """
    sys_name = system or current_system()
    user_home = home or Path.home()
    environ = os.environ if env is None else env
    names = _candidate_names(name, sys_name=sys_name, environ=environ)

    search_dirs = [
        *_sanitized_path_dirs(environ, sys_name=sys_name),
        user_home / ".local" / "bin",
        user_home / ".cargo" / "bin",
    ]
    for directory in search_dirs:
        for candidate_name in names:
            candidate = directory / candidate_name
            if candidate.is_file() and (sys_name == "Windows" or os.access(candidate, os.X_OK)):
                return Path(os.path.abspath(str(candidate)))

    return None


def _default_blender_globs(
    sys_name: str,
    user_home: Path,
    environ: Mapping[str, str],
) -> tuple[str, ...]:
    if sys_name == "Darwin":
        return (
            "/Applications/Blender*.app/Contents/MacOS/Blender",
            "/Applications/Blender*/Blender.app/Contents/MacOS/Blender",
            str(user_home / "Applications" / "Blender*.app" / "Contents" / "MacOS" / "Blender"),
        )
    if sys_name == "Windows":
        prog_files = (environ.get("ProgramFiles") or "").strip() or r"C:\Program Files"
        prog_x86 = (environ.get("ProgramFiles(x86)") or "").strip() or r"C:\Program Files (x86)"
        local_app = (environ.get("LOCALAPPDATA") or "").strip() or str(
            user_home / "AppData" / "Local"
        )
        return (
            str(Path(prog_files) / "Blender Foundation" / "Blender*" / "blender.exe"),
            str(Path(prog_x86) / "Blender Foundation" / "Blender*" / "blender.exe"),
            str(Path(local_app) / "Programs" / "Blender Foundation" / "Blender*" / "blender.exe"),
            str(Path(local_app) / "Blender Foundation" / "Blender*" / "blender.exe"),
            str(Path(local_app) / "Programs" / "Blender*" / "blender.exe"),
            str(user_home / "scoop" / "apps" / "blender" / "current" / "blender.exe"),
            str(Path(prog_x86) / "Steam" / "steamapps" / "common" / "Blender" / "blender.exe"),
        )
    return (
        "/usr/bin/blender",
        "/usr/local/bin/blender",
        "/snap/bin/blender",
        str(user_home / ".local" / "bin" / "blender"),
        "/opt/blender*/blender",
    )


def discover_blender_candidates(
    *,
    system: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
    globs: Sequence[str] | None = None,
) -> list[Path]:
    sys_name = system or current_system()
    user_home = home or Path.home()
    environ = os.environ if env is None else env

    found: list[Path] = []
    seen: set[str] = set()

    def _add(raw: str | None) -> None:
        if not raw:
            return
        cleaned = raw.strip()
        if not cleaned:
            return
        path = Path(cleaned).expanduser()
        if not path.is_file() or not os.access(path, os.X_OK):
            return
        real = os.path.normcase(os.path.realpath(str(path)))
        if real not in seen:
            seen.add(real)
            found.append(path)

    _add(environ.get("BLENDER_EXE"))
    patterns = (
        _default_blender_globs(sys_name, user_home, environ) if globs is None else tuple(globs)
    )
    for pattern in patterns:
        for match in sorted(glob.glob(pattern)):
            _add(match)
    _add(shutil.which("blender.exe" if sys_name == "Windows" else "blender"))
    return found


def parse_blender_version(text: str) -> tuple[int, int, int] | None:
    match = _BLENDER_VER_RE.search(text or "")
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def probe_blender_version(executable: Path) -> tuple[int, int, int] | None:
    try:
        proc = subprocess.run(
            [str(executable), "--version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return parse_blender_version(proc.stdout)


def probe_blender_addons_dir(executable: Path) -> Path | None:
    """Ask Blender directly for its active user scripts/addons directory, or return None."""
    env = {**os.environ, "BLENDERMCP_NO_UPDATE_CHECK": "1"}
    env.pop("BLENDER_USER_ADDONS", None)
    try:
        proc = subprocess.run(
            [
                str(executable),
                "--background",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python-expr",
                _PROBE_SCRIPTS_EXPR,
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        if line.startswith("BLENDER_AGY_SCRIPTS "):
            try:
                payload = json.loads(line[len("BLENDER_AGY_SCRIPTS ") :])
            except json.JSONDecodeError:
                return None
            if not isinstance(payload, dict):
                return None
            scripts = payload.get("scripts")
            if not isinstance(scripts, str):
                return None
            cleaned = scripts.strip()
            if not cleaned or "\x00" in cleaned:
                return None
            scripts_path = Path(cleaned)
            if not scripts_path.is_absolute():
                return None
            return scripts_path / "addons"
    return None


def detect_env_warnings(
    *,
    system: str | None = None,
    release: str | None = None,
    env: Mapping[str, str] | None = None,
    euid: int | None = None,
) -> list[str]:
    """Return actionable warnings for WSL or root/sudo environments."""
    sys_name = system or current_system()
    rel = platform.release() if release is None else release
    environ = os.environ if env is None else env
    warnings: list[str] = []

    if sys_name == "Linux" and (
        bool((environ.get("WSL_DISTRO_NAME") or "").strip())
        or bool((environ.get("WSL_INTEROP") or "").strip())
        or "microsoft" in rel.lower()
    ):
        warnings.append(
            "WSL detected: Antigravity Desktop on Windows reads "
            r"%USERPROFILE%\.gemini\config\plugins\blender-studio and cannot execute WSL paths. "
            "Run this command from Windows PowerShell instead."
        )

    if sys_name != "Windows":
        if euid is None:
            geteuid = getattr(os, "geteuid", None)
            effective_uid = geteuid() if callable(geteuid) else -1
        else:
            effective_uid = euid
        if effective_uid == 0:
            warnings.append(
                "Running as root/sudo: plugin and Blender addons will be written to root's home "
                "instead of your user account. Re-run without `sudo`."
            )
        elif bool((environ.get("SUDO_USER") or "").strip()):
            warnings.append(
                "SUDO_USER detected: verify that plugin and Blender addons are being written "
                "to your intended user account rather than another user via `sudo`."
            )

    return warnings


def select_newest_blender(
    candidates: Sequence[Path],
    version_probe: Callable[[Path], tuple[int, int, int] | None] = probe_blender_version,
) -> tuple[Path, tuple[int, int, int]] | None:
    discovered: list[tuple[tuple[int, int, int], Path]] = []
    for exe in candidates:
        ver = version_probe(exe)
        if ver is not None:
            discovered.append((ver, exe))
    if not discovered:
        return None
    ver, exe = max(discovered, key=lambda item: item[0])
    return exe, ver


def default_is_blender_running(*, system: str | None = None) -> bool:
    """Return True if Blender appears running, or fail safe (True) on detection error."""
    sys_name = system or current_system()
    if sys_name == "Windows":
        try:
            proc = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq blender.exe", "/NH"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return True
        if proc.returncode != 0:
            return True
        return "blender.exe" in proc.stdout.lower()

    pgrep = "/usr/bin/pgrep" if os.access("/usr/bin/pgrep", os.X_OK) else shutil.which("pgrep")
    if not pgrep:
        return True
    try:
        # Portable across BSD pgrep (macOS), procps-ng 3.x/4.x (Linux), and BusyBox
        proc = subprocess.run(
            [pgrep, "-x", "[bB]lender"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    # pgrep exits 0 if matched, 1 if no match, >=2 on error (fail safe -> True)
    return proc.returncode != 1
