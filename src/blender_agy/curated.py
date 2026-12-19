"""Curated compiler turning arjun988/blender-skills into two clean Antigravity skills.

Produces exactly two non-colliding `blender-*` skills:
- `blender-reference-match`: photo/concept-art matching loop + naming & polycount standards.
- `blender-art-direction`: consolidated specialized disciplines & core art styles as references.

Deliberately excludes duplicate technical skills (owned by EL4CTEO for Blender 5.2/5.3+),
thin stub packs, broken upstream YAML frontmatter, and Meshy/MESHY_API_KEY workflows.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from blender_agy import __version__

ARJUN_SKILLS_REPO_URL = "https://github.com/arjun988/blender-skills.git"

REQUIRED_SHARED_REFS: tuple[str, ...] = (
    "reference-image-match.md",
    "reference-analysis-template.md",
    "visual-match-checklist.md",
)

OPTIONAL_SHARED_REFS: tuple[str, ...] = (
    "naming-conventions.md",
    "polycount-budgets.md",
    "asset-pipeline.md",
    "validation-checklist.md",
)

ART_DIRECTION_TOPICS: tuple[tuple[str, str], ...] = (
    ("archviz", "Architectural visualization: scale, interior/exterior cameras & lighting"),
    ("vehicle-artist", "Cars, spacecraft, aircraft, mechs: blockout, object split, LODs"),
    ("prop-artist", "Everyday & hero props, kitbash libraries, silhouette/detail tiers"),
    ("creature-artist", "Organic creatures, quadruped & flying anatomy, silhouette readability"),
    ("set-dressing", "Narrative clutter, story clusters, environment density maps"),
    ("collision-proxy", "Convex engine colliders, UCX naming, simplified physics hulls"),
    ("realistic-style", "Photoreal AAA PBR material value calibration & scan cleanup"),
    ("stylized-style", "Exaggerated forms, painterly/NPR shading, color palette harmony"),
    ("horror-style", "Psychological horror layouts, analog props, lighting tension"),
    ("lowpoly-style", "Retro PS1/low-poly silhouette discipline & texel constraints"),
)

_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n*", re.DOTALL)
_MESHY_RE = re.compile(r"meshy", re.IGNORECASE)


def is_reparse_or_symlink(path: Path) -> bool:
    """Return True if path is a symlink or a Windows NTFS junction."""
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction()) if callable(is_junction) else False


def validate_no_escaping_symlinks(target: Path, allowed_root: Path) -> None:
    """Validate that `target` and all descendants stay strictly inside `allowed_root`.

    - Catches symlinked ancestor directories by resolving every entry unconditionally.
    - Rejects circular symlinks (`RuntimeError` -> `ValueError`).
    - Rejects ALL directory symlinks/junctions inside skill trees to prevent internal-link
      escapes and infinite recursion during `shutil.copytree`.
    """
    try:
        resolved_root = allowed_root.resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve allowed root {allowed_root}: {exc}") from exc

    def _check_entry(entry: Path) -> None:
        is_link = is_reparse_or_symlink(entry)
        try:
            resolved = entry.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"Refusing cyclic or broken symlink: {entry}") from exc
        try:
            resolved.relative_to(resolved_root)
        except ValueError as exc:
            raise ValueError(
                f"Refusing escaping symlink or ancestor outside skills repo: {entry} -> {resolved}"
            ) from exc
        if is_link and resolved.is_dir():
            raise ValueError(f"Refusing directory symlink inside skills repo: {entry}")

    _check_entry(target)
    if target.is_dir() and not is_reparse_or_symlink(target):
        for current, dirs, files in os.walk(target, followlinks=False):
            dirs.sort()
            current_path = Path(current)
            for name in (*dirs, *sorted(files)):
                _check_entry(current_path / name)


def strip_frontmatter(text: str) -> str:
    return _FRONTMATTER_RE.sub("", text, count=1).lstrip("\r\n")


def sanitize_arjun_markdown(
    text: str,
    *,
    parent_ref_replacement: str = "./",
) -> str:
    """Normalize stale BlenderMCP names, links, and strip any Meshy lines."""
    cleaned = text.replace("get_viewport_screenshot", "look")
    cleaned = cleaned.replace(
        "https://github.com/ahujasid/blender-mcp",
        "https://github.com/ahujasid/mcp-for-blender",
    )
    cleaned = cleaned.replace("ahujasid/blender-mcp", "ahujasid/mcp-for-blender")
    cleaned = cleaned.replace("../references/", parent_ref_replacement)
    # Strip any lines referencing Meshy / MESHY_API_KEY so upstream edits never leak them
    filtered_lines = [
        line for line in cleaned.splitlines(keepends=True) if not _MESHY_RE.search(line)
    ]
    return "".join(filtered_lines)


def _render_reference_match_skill(copied_refs: list[str]) -> str:
    rows = "\n".join(
        f"| `{name}` | [references/{name}](references/{name}) |" for name in copied_refs
    )
    return (
        "---\n"
        "name: blender-reference-match\n"
        "description: Match a user-supplied reference photo or concept art in Blender via a "
        "structured analysis, camera match, 3-tier geometry build, live `look` screenshot "
        "comparison loop, and game-ready naming/polycount standards.\n"
        "license: MIT\n"
        "metadata:\n"
        "  author: arjun988 (curated for blender-studio)\n"
        f'  version: "{__version__}"\n'
        "---\n\n"
        "# Reference Image Match & Production Standards\n\n"
        "Use this skill whenever the user attaches a photo, concept art, or render to recreate "
        "or match in Blender, or needs game-production naming prefixes (`COL_`, `SM_`, `MAT_`, "
        "`UCX_`) and triangle budgets.\n\n"
        "## Mandatory Workflow\n\n"
        "1. **Analyze first** using "
        "[reference-analysis-template.md](references/reference-analysis-template.md) "
        "before running any Blender MCP or `bpy` mutation.\n"
        "2. **Baseline & camera match** via live MCP `look` (from `blender-studio_blender-mcp`) "
        "before adding secondary detail.\n"
        "3. **Build in 3 geometry tiers**: silhouette blockout -> panel breaks/depth -> greebles.\n"
        "4. **Iterate with `look`** (max 3 comparison passes) and verify with "
        "[visual-match-checklist.md](references/visual-match-checklist.md).\n"
        "5. **Execute & verify in Blender 5.2/5.3+** using `blender-core`, "
        "`blender-hardsurface-modeling`, `blender-pbr-materials`, `blender-asset-qa` "
        "(`qa_check`), and `blender-export-pipelines` (`check_export`) — those remain "
        "authoritative for Blender 5.x `bpy` APIs.\n\n"
        "## Bundled References\n\n"
        "| File | Path |\n"
        "|---|---|\n"
        f"{rows}\n"
    )


def _render_art_direction_skill(included_topics: list[tuple[str, str, list[str]]]) -> str:
    rows = []
    for topic, summary, extra_refs in included_topics:
        links = [f"[guide](references/{topic}/guide.md)"]
        links.extend(f"[{Path(r).stem}](references/{topic}/{r})" for r in extra_refs)
        rows.append(f"| `{topic}` | {summary} | {', '.join(links)} |")
    table = "\n".join(rows)
    return (
        "---\n"
        "name: blender-art-direction\n"
        "description: Curated Blender art direction, specialized asset disciplines (archviz, "
        "vehicles, props, creatures, set dressing, collision proxies), and core visual styles "
        "(realistic, stylized, horror, low-poly). Pair with blender-core for Blender 5.x.\n"
        "license: MIT\n"
        "metadata:\n"
        "  author: arjun988 (curated for blender-studio)\n"
        f'  version: "{__version__}"\n'
        "---\n\n"
        "# Blender Art Direction & Specialized Disciplines\n\n"
        "Open only the matching reference guide below for creative direction, proportion rules, "
        "collider naming, or style constraints. Use `blender-core` and the `EL4CTEO` specialist "
        "skills (`blender-hardsurface-modeling`, `blender-pbr-materials`, `blender-rendering`, "
        "`blender-asset-qa`, `blender-export-pipelines`) for Blender 5.2/5.3+ `bpy` APIs, "
        "modifiers (such as Smooth by Angle instead of legacy Auto Smooth), and headless QA.\n\n"
        "For live viewport inspection, always call `look` from `blender-studio_blender-mcp`.\n\n"
        "## Curated Guides\n\n"
        "| Topic | Focus | References |\n"
        "|---|---|---|\n"
        f"{table}\n"
    )


def validate_arjun_repo(arjun_repo_dir: Path) -> Path:
    """Validate repo containment and return `.claude/skills` directory."""
    if not arjun_repo_dir.is_dir():
        raise FileNotFoundError(f"arjun988 repo directory not found: {arjun_repo_dir}")
    src_skills_root = arjun_repo_dir / ".claude" / "skills"
    if not src_skills_root.exists() and not is_reparse_or_symlink(src_skills_root):
        raise FileNotFoundError(
            f"Expected `.claude/skills` inside arjun988 repo: {src_skills_root}"
        )
    # Ensure `.claude` and `.claude/skills` stay inside arjun_repo_dir (never symlinked out)
    validate_no_escaping_symlinks(src_skills_root, arjun_repo_dir)
    if not src_skills_root.is_dir():
        raise FileNotFoundError(
            f"Expected `.claude/skills` directory inside arjun988 repo: {src_skills_root}"
        )
    return src_skills_root


def compile_curated_skills(arjun_repo_dir: Path, out_skills_dir: Path) -> list[str]:
    """Compile curated skills from `arjun_repo_dir` into `out_skills_dir`.

    Returns the sorted list of generated skill directory names.
    Raises FileNotFoundError or ValueError on missing required inputs or escaping symlinks.
    """
    src_skills_root = validate_arjun_repo(arjun_repo_dir)

    shared_refs_dir = src_skills_root / "references"
    if not shared_refs_dir.exists() and not is_reparse_or_symlink(shared_refs_dir):
        raise FileNotFoundError(f"Missing shared references directory: {shared_refs_dir}")
    validate_no_escaping_symlinks(shared_refs_dir, src_skills_root)
    if not shared_refs_dir.is_dir():
        raise FileNotFoundError(f"Missing shared references directory: {shared_refs_dir}")

    # 1. Build blender-reference-match
    ref_skill_dir = out_skills_dir / "blender-reference-match"
    ref_out_dir = ref_skill_dir / "references"
    ref_out_dir.mkdir(parents=True, exist_ok=True)

    copied_refs: list[str] = []
    for filename in (*REQUIRED_SHARED_REFS, *OPTIONAL_SHARED_REFS):
        src_file = shared_refs_dir / filename
        if not src_file.exists() and not is_reparse_or_symlink(src_file):
            if filename in REQUIRED_SHARED_REFS:
                raise FileNotFoundError(f"Missing required reference file: {src_file}")
            continue
        validate_no_escaping_symlinks(src_file, src_skills_root)
        if not src_file.is_file():
            if filename in REQUIRED_SHARED_REFS:
                raise FileNotFoundError(f"Expected regular file: {src_file}")
            continue
        raw = src_file.read_text(encoding="utf-8", errors="replace")
        (ref_out_dir / filename).write_text(
            sanitize_arjun_markdown(raw, parent_ref_replacement="./"),
            encoding="utf-8",
        )
        copied_refs.append(filename)

    (ref_skill_dir / "SKILL.md").write_text(
        _render_reference_match_skill(copied_refs),
        encoding="utf-8",
    )

    # 2. Build blender-art-direction
    art_skill_dir = out_skills_dir / "blender-art-direction"
    art_refs_root = art_skill_dir / "references"
    art_refs_root.mkdir(parents=True, exist_ok=True)

    included_topics: list[tuple[str, str, list[str]]] = []
    for topic, summary in ART_DIRECTION_TOPICS:
        topic_src = src_skills_root / topic
        skill_md = topic_src / "SKILL.md"
        if not topic_src.exists() and not is_reparse_or_symlink(topic_src):
            continue
        validate_no_escaping_symlinks(topic_src, src_skills_root)
        if not topic_src.is_dir() or not skill_md.is_file():
            continue

        topic_out = art_refs_root / topic
        topic_out.mkdir(parents=True, exist_ok=True)

        body = strip_frontmatter(skill_md.read_text(encoding="utf-8", errors="replace"))
        (topic_out / "guide.md").write_text(
            sanitize_arjun_markdown(
                body,
                parent_ref_replacement="../../../blender-reference-match/references/",
            ),
            encoding="utf-8",
        )

        extra_ref_names: list[str] = []
        sub_refs_dir = topic_src / "references"
        if sub_refs_dir.is_dir():
            for ref_file in sorted(sub_refs_dir.glob("*.md")):
                validate_no_escaping_symlinks(ref_file, src_skills_root)
                if not ref_file.is_file():
                    continue
                out_name = "reference-guide.md" if ref_file.name == "guide.md" else ref_file.name
                ref_text = ref_file.read_text(encoding="utf-8", errors="replace")
                (topic_out / out_name).write_text(
                    sanitize_arjun_markdown(
                        ref_text,
                        parent_ref_replacement="../../../blender-reference-match/references/",
                    ),
                    encoding="utf-8",
                )
                extra_ref_names.append(out_name)

        included_topics.append((topic, summary, extra_ref_names))

    if not included_topics:
        raise ValueError(f"No curated art-direction topics found in {src_skills_root}")

    (art_skill_dir / "SKILL.md").write_text(
        _render_art_direction_skill(included_topics),
        encoding="utf-8",
    )

    return sorted(["blender-reference-match", "blender-art-direction"])
