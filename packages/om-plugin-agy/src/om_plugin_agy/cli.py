"""CLI entry point for ``om-plugin-agy``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from . import installer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="om-plugin-agy",
        description="Install, uninstall, or check status of the unified AGY plugin in Omnigent.",
    )
    parser.add_argument(
        "command",
        choices=("install", "uninstall", "status"),
        help="Action to perform.",
    )
    parser.add_argument(
        "--omnigent-dir",
        default=None,
        help="Path to the target omnigent package directory (auto-detected if omitted).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output (default output is JSON).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "install":
            result = installer.install(args.omnigent_dir)
        elif args.command == "uninstall":
            result = installer.uninstall(args.omnigent_dir)
        else:
            result = installer.status(args.omnigent_dir)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
