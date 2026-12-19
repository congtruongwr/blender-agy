"""CLI entrypoint for `update-blender-agy` / `blender-agy`."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from blender_agy import __version__
from blender_agy.updater import UpdateConfig, run_update


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="update-blender-agy",
        description=(
            "Cross-platform installer and full-stack updater for Antigravity's "
            "blender-studio plugin (mcp-for-blender + EL4CTEO/blender-skills + "
            "curated arjun988/blender-skills)."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show planned actions without deleting, modifying, or running mutating commands.",
    )
    parser.add_argument(
        "--keep-old-blender",
        action="store_true",
        help="Preserve older Blender version config directories (default prunes when closed).",
    )
    parser.add_argument(
        "--no-arjun",
        action="store_true",
        help="Skip curated skills from arjun988/blender-skills (sync only EL4CTEO's 28 skills).",
    )
    parser.add_argument(
        "--blender-exe",
        type=str,
        default=None,
        help="Explicit Blender executable path (overrides auto-discovery).",
    )
    parser.add_argument(
        "--plugin-dir",
        type=str,
        default=None,
        help="Explicit Antigravity blender-studio plugin directory.",
    )
    validate_group = parser.add_mutually_exclusive_group()
    validate_group.add_argument(
        "--skip-validate",
        action="store_true",
        help="Skip `agy plugin validate --strict` (default auto-skips with warning if missing).",
    )
    validate_group.add_argument(
        "--require-validate",
        action="store_true",
        help="Fail closed in pre-flight if the `agy` CLI is not found.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        cfg = UpdateConfig.default(
            prune_old_blender=not args.keep_old_blender,
            include_arjun=not args.no_arjun,
            skip_validate=args.skip_validate,
            require_validate=args.require_validate,
            blender_exe=args.blender_exe,
            plugin_dir=args.plugin_dir,
        )
    except ValueError as exc:
        parser.error(str(exc))
    return run_update(cfg, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
