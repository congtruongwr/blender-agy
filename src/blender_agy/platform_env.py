"""Cross-platform OS paths, Blender discovery, and running-process checks."""

from __future__ import annotations

import glob
import os
import platform
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

_BLENDER_VER_RE = re.compile(r"Blender\s+(\d+)\.(\d+)(?:\.(\d+))?")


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


def _sanitized_path_env(environ: Mapping[str, str], *, sys_name: str) -> str:
    raw = environ.get("PATH") or ""
    sep = ";" if sys_name == "Windows" else os.pathsep
    # Exclude empty/relative CWD entries to prevent CWD hijacking (especially on Windows)
    parts = [
        p
        for p in raw.split(sep)
        if p and p.strip() not in (".", "./", ".\\") and Path(p).is_absolute()
    ]
    return sep.join(parts)


def resolve_executable(
    name: str,
    *,
    system: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path | None:
    """Resolve an executable to an absolute path (preserving symlink argv[0]), or None."""
    sys_name = system or current_system()
    user_home = home or Path.home()
    environ = os.environ if env is None else env
    filename = f"{name}.exe" if sys_name == "Windows" and not name.endswith(".exe") else name

    # 1. Active PATH (sanitized to absolute dirs so Windows CWD cannot hijack)
    path_str = _sanitized_path_env(environ, sys_name=sys_name)
    if path_str:
        found = shutil.which(filename, path=path_str) or shutil.which(name, path=path_str)
        if found:
            return Path(os.path.abspath(found))

    # 2. Common user tool install directories (~/.local/bin, ~/.cargo/bin)
    for directory in (user_home / ".local" / "bin", user_home / ".cargo" / "bin"):
        candidate = directory / filename
        if candidate.is_file() and os.access(candidate, os.X_OK):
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
            str(Path(local_app) / "Blender Foundation" / "Blender*" / "blender.exe"),
            str(Path(local_app) / "Programs" / "Blender*" / "blender.exe"),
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
