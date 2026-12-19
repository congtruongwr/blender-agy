from __future__ import annotations

from pathlib import Path

import pytest

from blender_agy import curated


def _make_fake_arjun_repo(root: Path) -> Path:
    repo = root / "arjun-blender-skills"
    skills = repo / ".claude" / "skills"
    refs = skills / "references"
    refs.mkdir(parents=True)

    (refs / "reference-image-match.md").write_text(
        "# Reference Image Match\nRun `get_viewport_screenshot` via `ahujasid/blender-mcp`.\n"
        "See `../references/naming-conventions.md`.\n",
        encoding="utf-8",
    )
    (refs / "reference-analysis-template.md").write_text(
        "# Reference Analysis Template\nFill palette and silhouette.\n",
        encoding="utf-8",
    )
    (refs / "visual-match-checklist.md").write_text(
        "# Visual Match Checklist\nCompare `get_viewport_screenshot`.\n",
        encoding="utf-8",
    )
    (refs / "naming-conventions.md").write_text(
        "# Naming Conventions\nUse `COL_`, `SM_`, `MAT_`, `UCX_`.\n",
        encoding="utf-8",
    )
    (refs / "polycount-budgets.md").write_text(
        "# Polycount Budgets\nHero prop: 5k-15k tris.\n",
        encoding="utf-8",
    )

    # Broken duplicate-key blender-director & meshy-3d that MUST be excluded
    director = skills / "blender-director"
    director.mkdir()
    (director / "SKILL.md").write_text(
        "---\nname: blender-director\nmetadata:\n  role: a\n  role: b\n---\n# Director\n",
        encoding="utf-8",
    )
    meshy = skills / "meshy-3d"
    meshy.mkdir()
    (meshy / "SKILL.md").write_text(
        "---\nname: meshy-3d\n---\nSet MESHY_API_KEY to use Meshy.\n",
        encoding="utf-8",
    )

    # Curated art-direction topics
    for topic in ("archviz", "vehicle-artist", "realistic-style", "stylized-style"):
        tdir = skills / topic
        (tdir / "references").mkdir(parents=True)
        (tdir / "SKILL.md").write_text(
            f"---\nname: {topic}\ndescription: Desc for {topic}\n---\n\n"
            f"# {topic}\nUse `get_viewport_screenshot` to check look.\n",
            encoding="utf-8",
        )
        (tdir / "references" / "notes.md").write_text(
            f"# {topic} notes\nFrom https://github.com/ahujasid/blender-mcp\n",
            encoding="utf-8",
        )

    return repo


def test_compile_curated_skills_generates_two_clean_skills_without_meshy(tmp_path: Path) -> None:
    repo = _make_fake_arjun_repo(tmp_path)
    out = tmp_path / "out_skills"
    out.mkdir()

    built = curated.compile_curated_skills(repo, out)
    assert built == ["blender-art-direction", "blender-reference-match"]

    ref_skill = out / "blender-reference-match"
    art_skill = out / "blender-art-direction"
    assert (ref_skill / "SKILL.md").is_file()
    assert (art_skill / "SKILL.md").is_file()
    assert not (out / "blender-meshy-3d").exists()
    assert not (out / "meshy-3d").exists()
    assert not (out / "blender-director").exists()

    # Check rewritten references & zero stale MCP tool names / zero Meshy mentions
    all_generated_text = "\n".join(p.read_text(encoding="utf-8") for p in out.rglob("*.md"))
    assert "get_viewport_screenshot" not in all_generated_text
    assert "ahujasid/blender-mcp" not in all_generated_text
    assert "MESHY_API_KEY" not in all_generated_text
    assert "meshy" not in all_generated_text.lower()
    assert "`look`" in (ref_skill / "references" / "reference-image-match.md").read_text(
        encoding="utf-8"
    )
    assert "ahujasid/mcp-for-blender" in (
        ref_skill / "references" / "reference-image-match.md"
    ).read_text(encoding="utf-8")

    # Art direction sub-skill frontmatter must be stripped from guide.md
    archviz_guide = (art_skill / "references" / "archviz" / "guide.md").read_text(encoding="utf-8")
    assert not archviz_guide.startswith("---")
    assert "# archviz" in archviz_guide
    assert "`look`" in archviz_guide
    assert (art_skill / "references" / "archviz" / "notes.md").is_file()


def test_compile_curated_skills_fails_closed_when_required_files_missing(tmp_path: Path) -> None:
    repo = _make_fake_arjun_repo(tmp_path)
    (repo / ".claude" / "skills" / "references" / "reference-image-match.md").unlink()
    out = tmp_path / "out_skills"
    out.mkdir()

    with pytest.raises(FileNotFoundError, match=r"reference-image-match\.md"):
        curated.compile_curated_skills(repo, out)


def test_compile_curated_skills_rejects_escaping_symlink(tmp_path: Path) -> None:
    repo = _make_fake_arjun_repo(tmp_path)
    secret = tmp_path / "outside_secret.md"
    secret.write_text("top secret", encoding="utf-8")
    target = repo / ".claude" / "skills" / "references" / "naming-conventions.md"
    target.unlink()
    target.symlink_to(secret)

    out = tmp_path / "out_skills"
    out.mkdir()
    with pytest.raises(ValueError, match="escaping"):
        curated.compile_curated_skills(repo, out)


def test_compile_curated_skills_rejects_escaping_symlink_in_art_topic(tmp_path: Path) -> None:
    repo = _make_fake_arjun_repo(tmp_path)
    secret = tmp_path / "outside_secret.md"
    secret.write_text("top secret", encoding="utf-8")
    (repo / ".claude" / "skills" / "archviz" / "references" / "leak.md").symlink_to(secret)

    out = tmp_path / "out_skills"
    out.mkdir()
    with pytest.raises(ValueError, match="escaping"):
        curated.compile_curated_skills(repo, out)
