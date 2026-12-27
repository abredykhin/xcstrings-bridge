"""Command-line interface for xcstrings-bridge."""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
from typing import Sequence

from . import __version__
from .clean import DEFAULT_FILTER_COMMAND, clean_stream, format_files, install_filter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xcstrings-bridge",
        description="Canonicalize Xcode .xcstrings files and bridge them to Android resources.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # clean
    sub.add_parser(
        "clean",
        help="Git clean filter: read .xcstrings JSON from stdin and write canonical JSON to stdout.",
    )

    # format
    p_fmt = sub.add_parser(
        "format",
        help="Format one or more .xcstrings files in place with canonical key ordering.",
    )
    p_fmt.add_argument("files", nargs="+", type=pathlib.Path, help=".xcstrings files to format")
    p_fmt.add_argument(
        "--check",
        action="store_true",
        help="Exit with status 1 if any file is not already canonical without modifying files.",
    )

    # install-filter
    p_inst = sub.add_parser(
        "install-filter",
        help="Print or apply .gitattributes and git config rules for the xcstrings clean filter.",
    )
    p_inst.add_argument(
        "--repo",
        type=pathlib.Path,
        default=pathlib.Path("."),
        help="Path to the git repository root (default: current directory).",
    )
    p_inst.add_argument(
        "--command",
        dest="filter_command",
        default=DEFAULT_FILTER_COMMAND,
        help=f"Clean filter command to register (default: '{DEFAULT_FILTER_COMMAND}').",
    )
    p_inst.add_argument(
        "--apply",
        action="store_true",
        help="Write .gitattributes and update local .git/config instead of printing instructions.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "clean":
        try:
            clean_stream(sys.stdin, sys.stdout)
        except json.JSONDecodeError as exc:
            print(f"error: invalid JSON on stdin: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.command == "format":
        try:
            changed = format_files(args.files, check=args.check)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.check:
            for path in changed:
                print(f"would reformat: {path}", file=sys.stderr)
            return 1 if changed else 0
        for path in changed:
            print(f"formatted: {path}")
        return 0

    if args.command == "install-filter":
        try:
            result = install_filter(
                args.repo,
                apply=args.apply,
                command=args.filter_command,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"error: failed to configure git filter: {exc}", file=sys.stderr)
            return 1

        if result.applied:
            status = "updated" if result.gitattributes_updated else "already configured"
            print(f".gitattributes ({status}): {result.gitattributes_path}")
            print(f"git config filter.xcstrings.clean = {result.clean_command}")
            print(f"git config filter.xcstrings.smudge = {result.smudge_command}")
        else:
            print("# Add to .gitattributes:")
            print(result.gitattributes_line)
            print()
            print("# Run in your repository:")
            print(f'git config --local filter.xcstrings.clean "{result.clean_command}"')
            print(f'git config --local filter.xcstrings.smudge "{result.smudge_command}"')
        return 0

    parser.error(f"unknown command: {args.command}")
    return 2
