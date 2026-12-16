"""CLI entry point for installing, uninstalling, and inspecting the plugin."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from .installer import install, status, uninstall


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--omnigent-dir",
        default=None,
        help="Path to the target omnigent package directory (auto-detected if omitted).",
    )
    common.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )

    parser = argparse.ArgumentParser(
        prog="om-plugin-agy-model-switcher",
        description="Install, uninstall, or check status of the Omnigent AGY model switcher plugin.",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install", parents=[common], help="Install plugin hooks into Omnigent.")
    sub.add_parser("uninstall", parents=[common], help="Remove plugin hooks from Omnigent.")
    sub.add_parser("status", parents=[common], help="Show plugin installation status.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI main entry point."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "install":
            result = install(args.omnigent_dir)
        elif args.command == "uninstall":
            result = uninstall(args.omnigent_dir)
        elif args.command == "status":
            result = status(args.omnigent_dir)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except (FileNotFoundError, RuntimeError, ImportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        state = "installed" if result["installed"] else "not installed"
        print(f"om-plugin-agy-model-switcher: {state} ({result['omnigent_dir']})")
        if args.command == "status":
            print(f"  usage.py: {'present' if result['usage_installed'] else 'absent'}")
            print(f"  app.py:   {'present' if result['app_installed'] else 'absent'}")
        else:
            print(f"  usage.py changed: {result['usage_changed']}")
            print(f"  app.py changed:   {result['app_changed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
