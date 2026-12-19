# blender-agy

One-command, cross-platform installer and full-stack updater for Antigravity's **`blender-studio`** plugin on macOS, Linux, and Windows.

## What It Bundles

| Upstream Source | Role in `blender-studio` |
|---|---|
| [`ahujasid/mcp-for-blender`](https://github.com/ahujasid/mcp-for-blender) | Live two-way MCP server (`localhost:9876`, `look` viewport checks, `execute_blender_code`, Poly Haven / Sketchfab / AI 3D) + Blender addon `blender_mcp.py` |
| [`EL4CTEO/blender-skills`](https://github.com/EL4CTEO/blender-skills) | **28** Blender 5.2 LTS / 5.3+ specialist execution skills + **45** headless/live `bpy` QA & pipeline tools |
| [`arjun988/blender-skills`](https://github.com/arjun988/blender-skills) *(curated)* | **2** clean, non-colliding `blender-*` skills compiled dynamically (`blender-reference-match` + `blender-art-direction`) with MCP tool names normalized to `look`, zero duplicate YAML keys, zero thin stubs, and no Meshy/API-key dependency |

## One-Line Install / Full Upgrade (Any Antigravity Device)

Requires [`uv`](https://docs.astral.sh/uv/getting-started/installation/), `git`, and Blender installed:

```bash
uvx --refresh --from https://github.com/congtruongwr/blender-agy/archive/refs/heads/main.tar.gz update-blender-agy
```

Preview without modifying anything:

```bash
uvx --refresh --from https://github.com/congtruongwr/blender-agy/archive/refs/heads/main.tar.gz update-blender-agy --dry-run
```

### Optional: Install Local Shortcut Command

Once installed globally as a `uv` tool, you can run `update-blender-agy` directly:

```bash
uv tool install --upgrade --force https://github.com/congtruongwr/blender-agy/archive/refs/heads/main.tar.gz
update-blender-agy
```

## CLI Options

| Flag | Description |
|---|---|
| `--dry-run` | Print planned actions without touching disk or running mutating commands |
| `--keep-old-blender` | Keep older Blender config directories (default prunes `< major.minor` directories after addon install succeeds and only when Blender is closed) |
| `--no-arjun` | Sync only the 28 `EL4CTEO/blender-skills` skills without the 2 curated `arjun988` skills |
| `--blender-exe PATH` | Explicit Blender executable path (for portable/custom drives, overrides auto-discovery) |
| `--plugin-dir PATH` | Explicit Antigravity `blender-studio` plugin destination directory |
| `--skip-validate` | Always skip `agy plugin validate --strict` (if `agy` CLI is missing, validation auto-skips with a warning) |
| `--require-validate` | Fail closed before making changes if the `agy` CLI is not found |
| `--version` | Show installed `blender-agy` version |

### Notes for Custom / Non-Standard Environments

- **Portable, Snap, Flatpak & `BLENDER_USER_SCRIPTS` / `BLENDER_USER_RESOURCES`:** `update-blender-agy` probes Blender directly via `bpy.utils.user_resource("SCRIPTS")` so addons install into the directory Blender actually loads (falling back to OS defaults if probing fails). If probing fails, a custom override env var is set, or a portable/custom layout is detected, older-version pruning is skipped automatically for safety. Note that probing briefly launches Blender in `--background --factory-startup` mode even during `--dry-run` (read-only).
- **WSL:** Run from Windows PowerShell so Antigravity Desktop on Windows sees `%USERPROFILE%\.gemini\config\plugins\blender-studio` and gets a Windows `uvx` path in `mcp_config.json`.
- **Avoid `sudo`:** Run as your normal user account so the plugin and Blender addons are not written into `/root` or `/var/root`.

## What One Run Does

1. **Resolves the newest installed Blender** across macOS, Linux, and Windows (fail-closed if none found).
2. **Refreshes `mcp-for-blender`** via managed Python 3.12 `uvx`, installs `blender_mcp.py` into the newest Blender's addons directory, and removes MCP `.bak` leftovers.
3. **Prunes older Blender config directories** (default on, only after addon install succeeds and only while Blender is closed; skip via `--keep-old-blender`).
4. **Enables `blender_mcp` headlessly** when Blender is closed.
5. **Updates & atomically syncs 30 skills** (`28` from `EL4CTEO/blender-skills` + `2` curated from `arjun988/blender-skills`) with escaping-symlink checks and rollback protection.
6. **Bootstraps/refreshes the Antigravity plugin shell** at `~/.gemini/config/plugins/blender-studio` (`plugin.json`, dynamic `mcp_config.json` with this device's `uvx` path, `rules/AGENTS.md`, `README.md`, `assets/logo.svg`).
7. **Validates strictly** via `agy plugin validate --strict` (auto-skips with a warning if `agy` is missing unless `--require-validate` is set) and verifies `run_in_blender.py --which` and `--list`.

## Development

```bash
uv sync --all-groups
uv run ruff format --check .
uv run ruff check .
uv run ty check src/
uv run pytest
uv build
```

If you move a local checkout of this repository to another directory, recreate the local virtualenv so its paths stay valid (your installed `update-blender-agy` tool and Antigravity plugin are unaffected):

```bash
# macOS / Linux
rm -rf .venv && uv sync --all-groups
```

```powershell
# Windows (PowerShell)
Remove-Item -Recurse -Force .venv; uv sync --all-groups
```
