"""CLI entrypoint for installing, uninstalling, and inspecting om-plugin-agy-swarm-panel."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from .installer import install, status, uninstall


def _build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--omnigent-dir",
        default=argparse.SUPPRESS,
        help="Path to the target omnigent package directory (auto-detected if omitted).",
    )

    parser = argparse.ArgumentParser(
        prog="om-plugin-agy-swarm-panel",
        description="Manage the AGY Swarm & Subagent Panel plugin inside Omnigent.",
        parents=[shared],
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install", parents=[shared], help="Install plugin hooks into Omnigent.")
    sub.add_parser("uninstall", parents=[shared], help="Remove plugin hooks from Omnigent.")
    sub.add_parser("status", parents=[shared], help="Check plugin installation status.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    omnigent_dir = getattr(args, "omnigent_dir", None)

    try:
        if args.command == "install":
            result = install(omnigent_dir=omnigent_dir)
        elif args.command == "uninstall":
            result = uninstall(omnigent_dir=omnigent_dir)
        elif args.command == "status":
            result = status(omnigent_dir=omnigent_dir)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
