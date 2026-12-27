"""Canonical JSON formatting and git clean filter helpers for .xcstrings catalogs."""

from __future__ import annotations

import json
import pathlib
import subprocess
from dataclasses import dataclass
from typing import Iterable, TextIO

GITATTRIBUTES_LINE = "*.xcstrings filter=xcstrings"
DEFAULT_FILTER_COMMAND = "xcstrings-bridge clean"


@dataclass(frozen=True)
class FilterInstallResult:
    """Summary of git clean filter configuration instructions or applied changes."""

    gitattributes_path: pathlib.Path
    gitattributes_line: str
    clean_command: str
    smudge_command: str
    applied: bool
    gitattributes_updated: bool


def canonicalize_json(text: str) -> str:
    """Parse JSON text and return canonical sorted-key JSON with a trailing newline."""
    data = json.loads(text)
    return json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def clean_stream(stdin: TextIO, stdout: TextIO) -> None:
    """Read an .xcstrings JSON document from stdin and write canonical JSON to stdout."""
    canonical = canonicalize_json(stdin.read())
    stdout.write(canonical)


def format_files(paths: Iterable[pathlib.Path], *, check: bool = False) -> list[pathlib.Path]:
    """Canonicalize .xcstrings files in place (or report unformatted files when check=True).

    Returns the list of files that were modified (or would be modified under check=True).
    """
    changed: list[pathlib.Path] = []
    for raw_path in paths:
        path = pathlib.Path(raw_path)
        original = path.read_text(encoding="utf-8")
        canonical = canonicalize_json(original)
        if original != canonical:
            changed.append(path)
            if not check:
                path.write_text(canonical, encoding="utf-8")
    return changed


def install_filter(
    repo_root: pathlib.Path,
    *,
    apply: bool = False,
    command: str = DEFAULT_FILTER_COMMAND,
) -> FilterInstallResult:
    """Return or apply .gitattributes and git config entries for the xcstrings clean filter."""
    root = pathlib.Path(repo_root).resolve()
    gitattributes = root / ".gitattributes"
    smudge_command = "cat"

    existing_lines: list[str] = []
    if gitattributes.exists():
        existing_lines = gitattributes.read_text(encoding="utf-8").splitlines()

    already_configured = any(
        line.strip() == GITATTRIBUTES_LINE or (
            line.strip().startswith("*.xcstrings") and "filter=xcstrings" in line.split()
        )
        for line in existing_lines
        if not line.strip().startswith("#")
    )

    updated = False
    if apply:
        if not already_configured:
            prefix = ""
            if gitattributes.exists():
                content = gitattributes.read_text(encoding="utf-8")
                prefix = content if (not content or content.endswith("\n")) else content + "\n"
            gitattributes.write_text(prefix + GITATTRIBUTES_LINE + "\n", encoding="utf-8")
            updated = True

        subprocess.run(
            ["git", "-C", str(root), "config", "--local", "filter.xcstrings.clean", command],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "-C", str(root), "config", "--local", "filter.xcstrings.smudge", smudge_command],
            check=True,
            capture_output=True,
            text=True,
        )

    return FilterInstallResult(
        gitattributes_path=gitattributes,
        gitattributes_line=GITATTRIBUTES_LINE,
        clean_command=command,
        smudge_command=smudge_command,
        applied=apply,
        gitattributes_updated=updated,
    )
