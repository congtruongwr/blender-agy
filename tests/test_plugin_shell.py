from __future__ import annotations

import json
from pathlib import Path

from blender_agy import plugin_shell as ps


def test_bootstrap_plugin_shell_creates_valid_manifest_dynamic_uvx_and_assets(
    tmp_path: Path,
) -> None:
    plugin_dir = tmp_path / "blender-studio"
    uvx = Path("/custom/device/bin/uvx")

    written = ps.bootstrap_plugin_shell(
        plugin_dir,
        uvx_bin=uvx,
        python_pin="3.12",
        include_arjun=True,
        dry_run=False,
    )
    assert len(written) == 5

    manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "blender-studio"
    assert manifest["displayName"] == "Blender Studio"
    assert manifest["logo"] == "assets/logo.svg"
    assert manifest["homepage"] == "https://github.com/congtruongwr/blender-agy"
    assert manifest["repository"] == "https://github.com/congtruongwr/blender-agy"
    assert len(manifest["suggestedPrompts"]) == 3
    allowed_keys = {
        "name",
        "displayName",
        "version",
        "description",
        "logo",
        "author",
        "homepage",
        "repository",
        "suggestedPrompts",
        "disabled",
    }
    assert set(manifest).issubset(allowed_keys)

    mcp_cfg = json.loads((plugin_dir / "mcp_config.json").read_text(encoding="utf-8"))
    server = mcp_cfg["mcpServers"]["blender-mcp"]
    assert server["command"] == str(uvx)
    assert server["args"] == ["--python", "3.12", "mcp-for-blender"]
    assert server["env"]["BLENDER_PORT"] == "9876"
    assert "/Users/congtruongwr" not in (plugin_dir / "mcp_config.json").read_text(encoding="utf-8")

    rules = (plugin_dir / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    assert "blender-reference-match" in rules
    assert "blender-art-direction" in rules
    assert "congtruongwr/blender-agy/archive/refs/heads/main.tar.gz" in rules
    assert "git+https://github.com/congtruongwr/blender-agy.git" not in rules
    assert "meshy" not in rules.lower()

    readme = (plugin_dir / "README.md").read_text(encoding="utf-8")
    assert "ahujasid/mcp-for-blender" in readme
    assert "EL4CTEO/blender-skills" in readme
    assert "arjun988/blender-skills" in readme
    assert "meshy" not in readme.lower()

    logo = (plugin_dir / "assets" / "logo.svg").read_text(encoding="utf-8")
    assert "<svg" in logo


def test_bootstrap_plugin_shell_without_arjun_omits_arjun_references(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "blender-studio-el4"
    ps.bootstrap_plugin_shell(
        plugin_dir,
        uvx_bin=Path("/usr/local/bin/uvx"),
        include_arjun=False,
        dry_run=False,
    )
    manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    assert "arjun988" not in manifest["description"]
    rules = (plugin_dir / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    assert "blender-reference-match" not in rules
    assert "all 28 skills" in rules


def test_bootstrap_plugin_shell_dry_run_writes_nothing(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "blender-studio"
    planned = ps.bootstrap_plugin_shell(
        plugin_dir,
        uvx_bin=Path("/usr/local/bin/uvx"),
        dry_run=True,
    )
    assert len(planned) == 5
    assert not plugin_dir.exists()
