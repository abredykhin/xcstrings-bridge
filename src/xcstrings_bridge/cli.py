"""Command-line interface for xcstrings-bridge."""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
from typing import Sequence

from . import CatalogError, __version__
from .clean import DEFAULT_FILTER_COMMAND, clean_stream, format_files, install_filter
from .compiler import (
    Catalog,
    DEFAULT_OUT_FILENAME,
    check_catalog,
    format_report,
    report_to_dict,
)
from .naming import format_swift_literal, resource_name, scan_swift_files


def _parse_locales(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    locales = [part.strip() for part in raw.split(",") if part.strip()]
    return locales or None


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

    # compile
    p_compile = sub.add_parser(
        "compile",
        help="Compile an iOS .xcstrings catalog into Android values*/ XML resource files.",
    )
    p_compile.add_argument(
        "--catalog",
        type=pathlib.Path,
        required=True,
        help="Path to Localizable.xcstrings.",
    )
    p_compile.add_argument(
        "--out",
        type=pathlib.Path,
        required=True,
        help="Android res/ directory where values*/ XML files will be written.",
    )
    p_compile.add_argument(
        "--locales",
        help="Optional comma-separated list of locales to compile (default: all locales in catalog).",
    )
    p_compile.add_argument(
        "--filename",
        default=DEFAULT_OUT_FILENAME,
        help=f"Output XML filename inside each values*/ folder (default: '{DEFAULT_OUT_FILENAME}').",
    )
    p_compile.add_argument(
        "--android-only",
        type=pathlib.Path,
        help="Optional hand-maintained strings.xml to check for resource name collisions.",
    )
    p_compile.add_argument(
        "--check",
        action="store_true",
        help="Check for drift and catalog errors without writing files (exits non-zero on failure).",
    )
    p_compile.add_argument(
        "--strict",
        action="store_true",
        help="Treat dropped translations and CLDR plural warnings as errors.",
    )

    # check
    p_check = sub.add_parser(
        "check",
        help="CI linter: validate placeholder/plural parity, XML drift, and Android references.",
    )
    p_check.add_argument(
        "--catalog",
        type=pathlib.Path,
        required=True,
        help="Path to Localizable.xcstrings.",
    )
    p_check.add_argument(
        "--out",
        type=pathlib.Path,
        help="Optional Android res/ directory to verify generated XML has zero drift.",
    )
    p_check.add_argument(
        "--locales",
        help="Optional comma-separated list of locales to validate.",
    )
    p_check.add_argument(
        "--filename",
        default=DEFAULT_OUT_FILENAME,
        help=f"Generated XML filename to check for drift (default: '{DEFAULT_OUT_FILENAME}').",
    )
    p_check.add_argument(
        "--android-src",
        type=pathlib.Path,
        help="Optional Android source tree to scan for unresolved R.string/R.plurals references.",
    )
    p_check.add_argument(
        "--android-only",
        type=pathlib.Path,
        help="Optional hand-maintained strings.xml whose names count as defined and cannot collide.",
    )
    p_check.add_argument(
        "--ref-prefix",
        default="R",
        help="Resource class prefix to match in Kotlin/Java sources (default: 'R').",
    )
    p_check.add_argument(
        "--strict",
        action="store_true",
        help="Fail on translation placeholder mismatches, dropped translations, and CLDR plural notes.",
    )

    # report
    p_report = sub.add_parser(
        "report",
        help="Print a per-locale translation coverage table, skipped keys, and parity notes.",
    )
    p_report.add_argument(
        "--catalog",
        type=pathlib.Path,
        required=True,
        help="Path to Localizable.xcstrings.",
    )
    p_report.add_argument(
        "--locales",
        help="Optional comma-separated list of locales to include.",
    )
    p_report.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Output machine-readable JSON instead of an aligned text table.",
    )

    # name
    p_name = sub.add_parser(
        "name",
        help="Print the deterministic Android resource name for an iOS String Catalog key.",
    )
    p_name.add_argument("key", help="iOS .xcstrings key (e.g. 'Synced %%lld files').")
    p_name.add_argument(
        "--catalog",
        type=pathlib.Path,
        help="Optional Localizable.xcstrings to also inspect resource kind and Kotlin arg types.",
    )

    # names-for
    p_names_for = sub.add_parser(
        "names-for",
        help="Scan Swift files and map localizing string literals to Android resource names.",
    )
    p_names_for.add_argument(
        "files",
        nargs="+",
        type=pathlib.Path,
        help="Swift source files to inspect.",
    )
    p_names_for.add_argument(
        "--catalog",
        type=pathlib.Path,
        help="Optional Localizable.xcstrings catalog to match extracted literals against.",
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

    if args.command == "compile":
        try:
            catalog = Catalog(args.catalog, locales=_parse_locales(args.locales))
        except (OSError, json.JSONDecodeError, CatalogError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        if args.check:
            problems = check_catalog(
                catalog,
                out_dir=args.out,
                filename=args.filename,
                android_only=args.android_only,
                strict=args.strict,
            )
            if problems:
                for line in problems:
                    print(f"error: {line}", file=sys.stderr)
                return 1
            print(f"ok: {len(catalog.locales)} locales up to date ({len(catalog.entries)} keys)")
            return 0

        problems = check_catalog(
            catalog,
            android_only=args.android_only,
            strict=args.strict,
        )
        if problems:
            for line in problems:
                print(f"error: {line}", file=sys.stderr)
            return 1

        counts = catalog.write(args.out, filename=args.filename)
        for entry in catalog.entries:
            for lang, msg in entry.notes:
                if msg.startswith("dropped"):
                    print(
                        f"warning: {json.dumps(entry.key, ensure_ascii=False)} [{lang}] {msg}",
                        file=sys.stderr,
                    )
        summary = ", ".join(f"{c.locale} {c.strings}+{c.plurals}" for c in counts)
        total_notes = sum(len(e.notes) for e in catalog.entries)
        print(
            f"compiled {len(counts)} locales ({summary}); "
            f"{len(catalog.skipped)} skipped, {total_notes} notes"
        )
        return 0

    if args.command == "check":
        try:
            catalog = Catalog(args.catalog, locales=_parse_locales(args.locales))
        except (OSError, json.JSONDecodeError, CatalogError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        problems = check_catalog(
            catalog,
            out_dir=args.out,
            filename=args.filename,
            android_src=args.android_src,
            android_only=args.android_only,
            ref_prefix=args.ref_prefix,
            strict=args.strict,
        )
        if problems:
            for line in problems:
                print(f"error: {line}", file=sys.stderr)
            return 1
        print(f"ok: {len(catalog.entries)} keys across {len(catalog.locales)} locales passed checks")
        return 0

    if args.command == "report":
        try:
            catalog = Catalog(args.catalog, locales=_parse_locales(args.locales))
        except (OSError, json.JSONDecodeError, CatalogError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        if args.as_json:
            print(json.dumps(report_to_dict(catalog), ensure_ascii=False, indent=2))
        else:
            print(format_report(catalog))
        return 1 if catalog.errors else 0

    if args.command == "name":
        if args.catalog:
            try:
                catalog = Catalog(args.catalog)
            except (OSError, json.JSONDecodeError, CatalogError, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
            entry = catalog.by_key.get(args.key)
            if entry is None:
                reason = dict(catalog.skipped).get(args.key)
                msg = f"not generated: {reason}" if reason else "not in catalog"
                print(msg, file=sys.stderr)
                return 1
            kind, arg_desc = catalog.describe_entry(entry)
            print(f"R.{kind}.{entry.name}")
            print(f"kind: {kind}")
            print(f"args: {', '.join(arg_desc) if arg_desc else 'none'}")
            return 0
        print(resource_name(args.key))
        return 0

    if args.command == "names-for":
        catalog: Catalog | None = None
        catalog_keys: list[str] | None = None
        skipped_reasons: dict[str, str] | None = None
        if args.catalog:
            try:
                catalog = Catalog(args.catalog)
            except (OSError, json.JSONDecodeError, CatalogError, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
            catalog_keys = [e.key for e in catalog.entries]
            skipped_reasons = dict(catalog.skipped)
        try:
            matches, unmatched = scan_swift_files(
                args.files,
                catalog_keys=catalog_keys,
                skipped_reasons=skipped_reasons,
            )
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        multi = len(args.files) > 1
        for m in matches:
            where = f"{m.file.name}:{m.line}" if multi else f"line {m.line}"
            print(f"{where}  {m.context} {format_swift_literal(m.literal)}")
            if len(m.keys) > 1:
                print(f"    {len(m.keys)} keys match; Swift argument types disambiguate:")
            for key in m.keys:
                if catalog is not None and key in catalog.by_key:
                    entry = catalog.by_key[key]
                    kind, arg_desc = catalog.describe_entry(entry)
                    print(f"    R.{kind}.{entry.name}")
                    if key != m.literal:
                        print(f"      key:  {format_swift_literal(key)}")
                    if arg_desc:
                        print(f"      args: {', '.join(arg_desc)}")
                else:
                    print(f"    {resource_name(key)}")
                    if key != m.literal:
                        print(f"      key:  {format_swift_literal(key)}")
        if unmatched:
            print(f"\nNo resource ({len(unmatched)}):")
            for item in unmatched:
                where = f"{item.file.name}:{item.line}" if multi else f"line {item.line}"
                print(f"  {where}  {item.context} {format_swift_literal(item.literal)}")
                detail = (
                    f"in catalog but skipped: {item.reason}"
                    if item.reason
                    else "not in catalog"
                )
                print(f"      {detail}")
        print(f"\n{len(matches)} matched, {len(unmatched)} unmatched.")
        return 0

    parser.error(f"unknown command: {args.command}")
    return 2
