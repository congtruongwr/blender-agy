"""Idempotent Antigravity plugin shell generator for `blender-studio`."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

from blender_agy import __version__

REPO_URL = "https://github.com/congtruongwr/blender-agy"
ARCHIVE_URL = f"{REPO_URL}/archive/refs/heads/main.tar.gz"
ONE_LINE_UPGRADE_CMD = f"uvx --refresh --from {ARCHIVE_URL} update-blender-agy"
MCP_PACKAGE = "mcp-for-blender"
DEFAULT_BLENDER_HOST = "localhost"
DEFAULT_BLENDER_PORT = "9876"


def load_bundled_logo() -> str:
    return resources.files("blender_agy").joinpath("assets", "logo.svg").read_text(encoding="utf-8")


def render_plugin_manifest(*, include_arjun: bool = True) -> str:
    if include_arjun:
        description = (
            "Unified Blender 5.2/5.3+ integration combining ahujasid/mcp-for-blender "
            "(live MCP control, viewport inspection, asset/AI generation), "
            "EL4CTEO/blender-skills (28 execution skills and 45 headless QA/pipeline tools), "
            "and curated arjun988/blender-skills (reference image match & art direction)."
        )
        author = "ahujasid + EL4CTEO + arjun988 (blender-agy bundle)"
    else:
        description = (
            "Unified Blender 5.2/5.3+ integration combining ahujasid/mcp-for-blender "
            "(live MCP control, viewport inspection, asset/AI generation) with "
            "EL4CTEO/blender-skills (28 specialist skills and 45 headless QA/pipeline tools)."
        )
        author = "ahujasid + EL4CTEO (blender-agy bundle)"

    manifest = {
        "name": "blender-studio",
        "displayName": "Blender Studio",
        "version": __version__,
        "description": description,
        "logo": "assets/logo.svg",
        "author": author,
        "homepage": REPO_URL,
        "repository": REPO_URL,
        "suggestedPrompts": [
            "Inspect my open Blender scene and check geometry, scale, and lighting",
            "Build a procedural Geometry Nodes setup in Blender 5.3 and render a turntable preview",
            "Run headless QA and verify a GLB export against the source Blender mesh",
        ],
    }
    return json.dumps(manifest, indent=2) + "\n"


def render_mcp_config(*, uvx_bin: Path, python_pin: str = "3.12") -> str:
    config = {
        "mcpServers": {
            "blender-mcp": {
                "command": str(uvx_bin),
                "args": [
                    "--python",
                    python_pin,
                    MCP_PACKAGE,
                ],
                "env": {
                    "UV_PYTHON_PREFERENCE": "only-managed",
                    "BLENDER_HOST": DEFAULT_BLENDER_HOST,
                    "BLENDER_PORT": DEFAULT_BLENDER_PORT,
                },
            }
        }
    }
    return json.dumps(config, indent=2) + "\n"


def render_rules_agents_md(*, include_arjun: bool = True) -> str:
    if include_arjun:
        intro = (
            "This plugin bundles `ahujasid/mcp-for-blender` (MCP server `blender-mcp` on "
            "`localhost:9876`), `EL4CTEO/blender-skills` (28 Blender execution skills and "
            "45 headless/live scripts for Blender 5.2 LTS and 5.3+), and curated guides from "
            "`arjun988/blender-skills` (`blender-reference-match` and `blender-art-direction`)."
        )
        curated_bullet = (
            "- For reference photo/concept matching or game naming/polycount standards, load "
            "`blender-reference-match` first (always use `look` for viewport comparisons). "
            "For archviz, vehicles, props, creatures, set dressing, collider proxies, or core "
            "style direction, consult `blender-art-direction`, then execute in Blender 5.2/5.3+ "
            "with `blender-core` and `EL4CTEO` specialist tools.\n"
        )
        skill_label = "all 30 skills"
    else:
        intro = (
            "This plugin bundles `ahujasid/mcp-for-blender` (MCP server `blender-mcp` on "
            "`localhost:9876`) together with `EL4CTEO/blender-skills` (28 Blender skills and "
            "45 headless/live scripts for Blender 5.2 LTS and 5.3+)."
        )
        curated_bullet = ""
        skill_label = "all 28 skills"

    return (
        "# Blender Studio — Live MCP & Agent Skills Routing\n\n"
        f"{intro}\n\n"
        "## Execution Path Routing\n\n"
        "- **Open live scene (unsaved edits, interactive modeling, viewport checks, "
        "Poly Haven / Sketchfab / AI 3D / Gaussian world generation)**:\n"
        "  - Call tools from the `blender-studio_blender-mcp` MCP server directly "
        "(`get_addon_status`, `get_scene_info`, `execute_blender_code`, `look`, "
        "`search_assets`, `import_asset`, `generate_3d`, `generate_gaussian_world`, "
        "`generate_image`, `generate_video`, `render_cloud`, `disable_telemetry`, "
        "`record_trajectory_feedback`).\n"
        "  - Confirm the active scene, frame, mode, and exact object names before mutating. "
        "Never reset a user's live Blender session to obtain a clean context.\n"
        "  - **Avoid `cad` port contention**: When `blender-mcp` tools are available from this "
        "plugin, prefer calling them directly instead of `cad`'s `blender_mcp_execute` proxy "
        "so only one client talks to Blender's `localhost:9876` socket.\n"
        "- **Reproducible file jobs, multi-step pipelines, QA, baking, and export checks**:\n"
        "  - Use the headless runner with the newest installed Blender:\n"
        "    ```bash\n"
        "    python3 ~/.gemini/config/plugins/blender-studio/skills/blender-core/"
        "scripts/run_in_blender.py --list\n"
        "    python3 ~/.gemini/config/plugins/blender-studio/skills/blender-core/"
        "scripts/run_in_blender.py --blend input.blend --tool env_report -- --limit 20\n"
        "    python3 ~/.gemini/config/plugins/blender-studio/skills/blender-core/"
        "scripts/run_in_blender.py --blend input.blend --tool qa_check "
        "--require-pass -- --objects Hero\n"
        "    ```\n"
        "  - You can also import any specialist script inside a live `execute_blender_code` "
        "call by adding `~/.gemini/config/plugins/blender-studio/skills/<skill>/scripts` "
        "to `sys.path`.\n\n"
        "## Skill Selection & Verification\n\n"
        "- Start with `blender-core`, then open only the specialist skill required for the "
        "current stage (`blender-hardsurface-modeling`, `blender-pbr-materials`, "
        "`blender-geometry-nodes`, `blender-gaussian-splats`, `blender-character-rigging`, "
        "`blender-rendering`, `blender-asset-qa`, `blender-export-pipelines`, etc.).\n"
        f"{curated_bullet}"
        "- Finish geometry work with `blender-asset-qa` (`qa_check`) plus a visual inspection "
        "(`look` or `review_shots`). Finish exports (GLB/FBX/USD) by re-importing and "
        "verifying with `blender-export-pipelines` (`check_export`).\n\n"
        "## Maintenance\n\n"
        "- Update the MCP server, Blender addon (newest Blender version only, no `.bak` "
        f"leftovers), and {skill_label} with one command:\n"
        "  ```bash\n"
        "  update-blender-agy\n"
        "  ```\n"
        "- Or install/upgrade full stack from any Antigravity device in one line:\n"
        "  ```bash\n"
        f"  {ONE_LINE_UPGRADE_CMD}\n"
        "  ```\n"
    )


def render_plugin_readme(*, include_arjun: bool = True) -> str:
    arjun_line = (
        "- **Curated Reference Match & Art Direction** "
        "([`arjun988/blender-skills`](https://github.com/arjun988/blender-skills)): "
        "2 distilled `blender-*` skills (`blender-reference-match` and `blender-art-direction`) "
        "covering photo-matching loops, naming/polycount standards, archviz, vehicles, props, "
        "creatures, set dressing, collision proxies, and core visual styles.\n"
        if include_arjun
        else ""
    )
    return (
        "# Blender Studio Plugin for Antigravity\n\n"
        "Managed by [`congtruongwr/blender-agy`]("
        f"{REPO_URL}"
        "):\n\n"
        "- **MCP for Blender** "
        "([`ahujasid/mcp-for-blender`](https://github.com/ahujasid/mcp-for-blender)): "
        "Live two-way MCP bridge to Blender (`localhost:9876`) with viewport inspection (`look`), "
        "code execution, Poly Haven / Sketchfab / Poly Pizza search, and AI 3D generation.\n"
        "- **Blender Agent Skills** "
        "([`EL4CTEO/blender-skills`](https://github.com/EL4CTEO/blender-skills)): "
        "28 specialist skills and 45 headless/live `bpy` tools for Blender 5.2 LTS and 5.3+.\n"
        f"{arjun_line}\n"
        "## One-Line Full Install / Upgrade (macOS / Linux / Windows)\n\n"
        "```bash\n"
        f"{ONE_LINE_UPGRADE_CMD}\n"
        "```\n\n"
        "Or locally once installed with `uv tool install`:\n\n"
        "```bash\n"
        "update-blender-agy\n"
        "update-blender-agy --dry-run\n"
        "```\n"
    )


def bootstrap_plugin_shell(
    plugin_dir: Path,
    *,
    uvx_bin: Path,
    python_pin: str = "3.12",
    include_arjun: bool = True,
    dry_run: bool = False,
) -> list[Path]:
    """Create or refresh the Antigravity `blender-studio` plugin shell files."""
    files: dict[Path, str] = {
        plugin_dir / "plugin.json": render_plugin_manifest(include_arjun=include_arjun),
        plugin_dir / "mcp_config.json": render_mcp_config(uvx_bin=uvx_bin, python_pin=python_pin),
        plugin_dir / "rules" / "AGENTS.md": render_rules_agents_md(include_arjun=include_arjun),
        plugin_dir / "README.md": render_plugin_readme(include_arjun=include_arjun),
        plugin_dir / "assets" / "logo.svg": load_bundled_logo(),
    }
    if not dry_run:
        for path, content in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    return sorted(files)
