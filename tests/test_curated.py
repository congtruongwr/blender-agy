from __future__ import annotations

from pathlib import Path

import pytest

from blender_agy import curated


def _try_symlink(link: Path, target: Path, *, target_is_directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable in this environment: {exc}")


def _make_fake_arjun_repo(root: Path) -> Path:
    repo = root / "arjun-blender-skills"
    skills = repo / ".claude" / "skills"
    refs = skills / "references"
    refs.mkdir(parents=True)

    (refs / "reference-image-match.md").write_text(
        "# Reference Image Match\n"
        "Run `get_viewport_screenshot` via `ahujasid/blender-mcp`.\n"
        "See `../references/naming-conventions.md`.\n"
        "Optional Meshy flow: set MESHY_API_KEY.\n",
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

    # Curated art-direction topics (including guide.md collision test in archviz/references)
    for topic in ("archviz", "vehicle-artist", "realistic-style", "stylized-style"):
        tdir = skills / topic
        (tdir / "references").mkdir(parents=True)
        (tdir / "SKILL.md").write_text(
            f"---\nname: {topic}\ndescription: Desc for {topic}\n---\n\n"
            f"# {topic}\nUse `get_viewport_screenshot` and `../references/naming-conventions.md`.\n"
            f"Ignore meshy-3d here too.\n",
            encoding="utf-8",
        )
        (tdir / "references" / "notes.md").write_text(
            f"# {topic} notes\nFrom https://github.com/ahujasid/blender-mcp\n",
            encoding="utf-8",
        )
    (skills / "archviz" / "references" / "guide.md").write_text(
        "# Extra Archviz Ref\n", encoding="utf-8"
    )

    return repo


def test_compile_curated_skills_generates_two_clean_skills_and_rewrites_links(
    tmp_path: Path,
) -> None:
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

    all_generated_text = "\n".join(p.read_text(encoding="utf-8") for p in out.rglob("*.md"))
    assert "get_viewport_screenshot" not in all_generated_text
    assert "ahujasid/blender-mcp" not in all_generated_text
    assert "MESHY_API_KEY" not in all_generated_text
    assert "meshy" not in all_generated_text.lower()

    ref_match_text = (ref_skill / "references" / "reference-image-match.md").read_text(
        encoding="utf-8"
    )
    assert "`look`" in ref_match_text
    assert "ahujasid/mcp-for-blender" in ref_match_text
    # Relative link inside references/ resolves to sibling ./naming-conventions.md
    assert "`./naming-conventions.md`" in ref_match_text
    assert "references/references/" not in ref_match_text

    # Art direction guide preserves compiled guide.md AND renames colliding references/guide.md
    archviz_guide = (art_skill / "references" / "archviz" / "guide.md").read_text(encoding="utf-8")
    assert not archviz_guide.startswith("---")
    assert "# archviz" in archviz_guide
    assert "../../../blender-reference-match/references/naming-conventions.md" in archviz_guide
    assert (art_skill / "references" / "archviz" / "reference-guide.md").is_file()


def test_compile_curated_skills_fails_closed_when_required_files_missing(tmp_path: Path) -> None:
    repo = _make_fake_arjun_repo(tmp_path)
    (repo / ".claude" / "skills" / "references" / "reference-image-match.md").unlink()
    out = tmp_path / "out_skills"
    out.mkdir()

    with pytest.raises(FileNotFoundError, match=r"reference-image-match\.md"):
        curated.compile_curated_skills(repo, out)


def test_compile_curated_skills_rejects_escaping_symlink_and_symlinked_ancestors(
    tmp_path: Path,
) -> None:
    # Case 1: direct file symlink escaping repo
    repo = _make_fake_arjun_repo(tmp_path / "case1")
    secret = tmp_path / "outside_secret.md"
    secret.write_text("top secret", encoding="utf-8")
    target = repo / ".claude" / "skills" / "references" / "naming-conventions.md"
    target.unlink()
    _try_symlink(target, secret)

    out1 = tmp_path / "out1"
    out1.mkdir()
    with pytest.raises(ValueError, match="escaping"):
        curated.compile_curated_skills(repo, out1)

    # Case 2: symlinked parent `references/` directory pointing outside repo (C1 bypass)
    repo2 = _make_fake_arjun_repo(tmp_path / "case2")
    outside_refs = tmp_path / "outside_refs"
    outside_refs.mkdir()
    for f in (
        "reference-image-match.md",
        "reference-analysis-template.md",
        "visual-match-checklist.md",
    ):
        (outside_refs / f).write_text("leak", encoding="utf-8")
    import shutil

    shutil.rmtree(repo2 / ".claude" / "skills" / "references")
    _try_symlink(
        repo2 / ".claude" / "skills" / "references", outside_refs, target_is_directory=True
    )
    with pytest.raises(ValueError, match=r"escaping|directory symlink"):
        curated.compile_curated_skills(repo2, tmp_path / "out2")

    # Case 3: internal dir symlink inside `.claude/skills` (C1 bypass)
    repo3 = _make_fake_arjun_repo(tmp_path / "case3")
    internal_dir = repo3 / ".claude" / "skills" / "internal_dir"
    internal_dir.mkdir()
    (internal_dir / "SKILL.md").write_text("---\nname: archviz\n---\n# Archviz\n", encoding="utf-8")
    shutil.rmtree(repo3 / ".claude" / "skills" / "archviz")
    _try_symlink(repo3 / ".claude" / "skills" / "archviz", internal_dir, target_is_directory=True)
    with pytest.raises(ValueError, match="directory symlink"):
        curated.compile_curated_skills(repo3, tmp_path / "out3")

    # Case 4: circular symlink raises ValueError (not uncaught RuntimeError)
    repo4 = _make_fake_arjun_repo(tmp_path / "case4")
    a = repo4 / ".claude" / "skills" / "archviz" / "references" / "loop_a.md"
    b = repo4 / ".claude" / "skills" / "archviz" / "references" / "loop_b.md"
    _try_symlink(a, b)
    _try_symlink(b, a)
    with pytest.raises(ValueError, match=r"cyclic|escaping"):
        curated.compile_curated_skills(repo4, tmp_path / "out4")
