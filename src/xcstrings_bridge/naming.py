"""Deterministic Android resource naming and SwiftUI/Swift string literal extraction."""

from __future__ import annotations

import hashlib
import pathlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Iterator, Sequence

from .specifiers import ArgToken, PercentToken, SPEC_RE, SubToken, TextToken, tokenize

SLUG_LIMIT = 40
HASH_LEN = 6

# Standard SwiftUI and Foundation APIs whose string literal arguments are localized keys.
LOCALIZING_CALLS: frozenset[str] = frozenset(
    {
        "Text",
        "LocalizedStringKey",
        "LocalizedStringResource",
        "Label",
        "Button",
        "Toggle",
        "TextField",
        "SecureField",
        "Picker",
        "Section",
        "Link",
        "Menu",
        "NavigationLink",
        "Stepper",
        "DatePicker",
        "LabeledContent",
        "ProgressView",
        "ShareLink",
        "ContentUnavailableView",
        "navigationTitle",
        "accessibilityLabel",
        "accessibilityHint",
        "accessibilityValue",
        "accessibilityAction",
        "alert",
        "confirmationDialog",
        "help",
        "badge",
        "searchable",
        "localized",
    }
)

# Parameter labels whose string literals are never catalog lookup keys.
NON_KEY_LABELS: frozenset[str] = frozenset(
    {"verbatim", "comment", "defaultValue", "table", "bundle"}
)

# Labelled parameters on localizing calls that carry user-facing copy.
COPY_LABELS: frozenset[str] = frozenset(
    {"", "localized", "title", "label", "message", "prompt", "header", "footer", "hint"}
)


@dataclass(frozen=True)
class SwiftLiteral:
    """A string literal extracted from Swift source code."""

    line: int
    context: str
    parts: tuple[str | None, ...]

    @property
    def literal(self) -> str:
        return "".join("\x00" if p is None else p for p in self.parts)

    @property
    def has_interpolation(self) -> bool:
        return any(p is None for p in self.parts)


@dataclass(frozen=True)
class SwiftKeyMatch:
    """A Swift literal mapped to one or more catalog keys (or directly hashed)."""

    file: pathlib.Path
    line: int
    context: str
    literal: str
    keys: tuple[str, ...]


@dataclass(frozen=True)
class SwiftUnmatched:
    """A localizing Swift literal that did not match any key in the supplied catalog."""

    file: pathlib.Path
    line: int
    context: str
    literal: str
    reason: str | None = None


def resource_name(key: str, *, slug_limit: int = SLUG_LIMIT, hash_len: int = HASH_LEN) -> str:
    """Derive a deterministic, collision-safe Android XML resource identifier from an iOS key."""
    text = re.sub(r"\$?\{\w*\}", " ", SPEC_RE.sub(" ", key))
    text = text.replace("'", "").replace("\u2019", "")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    words = re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower())
    slug = ""
    for word in words:
        candidate = word if not slug else f"{slug}_{word}"
        if len(candidate) > slug_limit:
            if not slug:
                slug = word[:slug_limit]
            break
        slug = candidate
    if not slug:
        slug = "s"
    elif slug[0].isdigit():
        slug = f"n_{slug}"
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:hash_len]
    return f"{slug}_{digest}"


def normalize_key(key: str) -> str:
    """Normalize a catalog key for matching against interpolated Swift literals.

    Every argument or substitution becomes '\\x00' and '%%' becomes '%'.
    """
    out: list[str] = []
    for token in tokenize(key):
        if isinstance(token, TextToken):
            out.append(token.value)
        elif isinstance(token, PercentToken):
            out.append("%")
        elif isinstance(token, (ArgToken, SubToken)):
            out.append("\x00")
    return "".join(out)


def format_swift_literal(literal: str) -> str:
    """Format an extracted literal with Swift-style quoting and \\(...) interpolation markers."""
    body = (
        literal.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return '"' + body.replace("\x00", "\\(...)") + '"'


def is_localizing_context(context: str) -> bool:
    """Return True if a call context represents a SwiftUI/Foundation localizing API."""
    label = _context_label(context)
    if label in NON_KEY_LABELS:
        return False
    if context == "String(localized:)":
        return True
    func = context.split("(")[0]
    return func in LOCALIZING_CALLS and (label if "(" in context else "") in COPY_LABELS


def _context_label(context: str) -> str:
    if context.endswith(":)"):
        return context[context.find("(") + 1 : -2]
    return context.rstrip(":")


def swift_literals(src: str) -> Iterator[SwiftLiteral]:
    """Yield SwiftLiteral objects for every string literal in Swift source text."""
    i = 0
    n = len(src)
    line = 1
    while i < n:
        ch = src[i]
        if ch == "\n":
            line += 1
            i += 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            # Swift supports nested /* ... */ block comments.
            depth = 1
            j = i + 2
            while j < n and depth > 0:
                if src.startswith("/*", j):
                    depth += 1
                    j += 2
                elif src.startswith("*/", j):
                    depth -= 1
                    j += 2
                else:
                    j += 1
            line += src.count("\n", i, j)
            i = j
        elif ch == '"' or (ch == "#" and src.startswith('#"', i)):
            start_line = line
            raw = ch == "#"
            quote_pos = i + (1 if raw else 0)
            multi = src.startswith('"""', quote_pos)
            context = _call_context(src, i)
            parts, j = _read_literal(src, quote_pos + (3 if multi else 1), multi=multi, raw=raw)
            line += src.count("\n", i, j)
            if multi:
                parts = _dedent(parts)
            yield SwiftLiteral(line=start_line, context=context, parts=tuple(parts))
            i = j
        else:
            i += 1


def _read_literal(src: str, i: int, *, multi: bool, raw: bool) -> tuple[list[str | None], int]:
    close = ('"""' if multi else '"') + ("#" if raw else "")
    esc = "\\#" if raw else "\\"
    parts: list[str | None] = []
    buf: list[str] = []
    n = len(src)
    while i < n:
        if src.startswith(close, i):
            i += len(close)
            break
        if src.startswith(esc, i):
            i += len(esc)
            c = src[i] if i < n else ""
            if c == "(":
                depth = 1
                i += 1
                while i < n and depth > 0:
                    if src[i] == "(":
                        depth += 1
                    elif src[i] == ")":
                        depth -= 1
                    elif src[i] == '"':
                        _, i = _read_literal(src, i + 1, multi=False, raw=False)
                        continue
                    i += 1
                parts.append("".join(buf))
                buf = []
                parts.append(None)
                continue
            if c == "u" and src.startswith("{", i + 1):
                j = src.find("}", i)
                if j > i + 2:
                    buf.append(chr(int(src[i + 2 : j], 16)))
                    i = j + 1
                    continue
            if c == "\n" and multi:
                i += 1
                continue
            buf.append({"n": "\n", "t": "\t", "r": "\r", "0": "\0"}.get(c, c))
            i += 1
            continue
        if not multi and src[i] == "\n":
            break
        buf.append(src[i])
        i += 1
    parts.append("".join(buf))
    return parts, i


def _dedent(parts: Sequence[str | None]) -> list[str | None]:
    text = "\x01".join("" if p is None else p.replace("\x01", "") for p in parts)
    if text.startswith("\n"):
        text = text[1:]
    lines = text.split("\n")
    indent = ""
    if lines and not lines[-1].strip():
        match = re.match(r"[ \t]*", lines[-1])
        indent = match.group(0) if match else ""
        lines = lines[:-1]
    dedented = "\n".join(ln[len(indent) :] if ln.startswith(indent) else ln for ln in lines)
    out: list[str | None] = []
    for idx, chunk in enumerate(dedented.split("\x01")):
        if idx:
            out.append(None)
        out.append(chunk)
    return out


def _call_context(src: str, i: int) -> str:
    """Identify the enclosing Swift call and argument label, e.g. 'Text' or 'String(localized:)'."""
    j = i - 1
    while j >= 0 and src[j] in " \t\n":
        j -= 1
    label = ""
    if j >= 0 and src[j] == ":":
        k = j - 1
        while k >= 0 and (src[k].isalnum() or src[k] == "_"):
            k -= 1
        label = src[k + 1 : j]
        j = k
        while j >= 0 and src[j] in " \t\n":
            j -= 1
    if j < 0 or src[j] not in "(,":
        return f"{label}:" if label else ""

    depth = 0
    k = j
    floor = max(0, j - 3000)
    while k >= floor:
        ch = src[k]
        if ch in ")]}":
            depth += 1
        elif ch in "([{":
            if depth == 0:
                if ch != "(":
                    return ""
                break
            depth -= 1
        k -= 1
    if k < floor:
        return ""
    match = re.search(r"([A-Za-z_][A-Za-z0-9_]*)\s*$", src[max(0, k - 200) : k])
    func = match.group(1) if match else ""
    if label == "localized" or func == "localized":
        return "String(localized:)"
    return f"{func}({label}:)" if label else func


def scan_swift_files(
    files: Sequence[pathlib.Path],
    *,
    catalog_keys: Iterable[str] | None = None,
    skipped_reasons: dict[str, str] | None = None,
) -> tuple[list[SwiftKeyMatch], list[SwiftUnmatched]]:
    """Scan Swift source files for localized string literals.

    When catalog_keys is provided, literals are matched against those exact keys and
    their normalized interpolated forms; unmatched localizing literals are returned in
    the second list. When catalog_keys is None, every localizing literal is returned
    as a direct match.
    """
    skipped_map: dict[str, str] = {}
    if skipped_reasons:
        for key, why in skipped_reasons.items():
            skipped_map[key] = why
            skipped_map[f"\x02{normalize_key(key)}"] = why

    index: dict[str, list[str]] | None = None
    if catalog_keys is not None:
        index = {}
        for key in catalog_keys:
            index.setdefault(key, []).append(key)
            if any(isinstance(t, (ArgToken, SubToken)) for t in tokenize(key)):
                index.setdefault(f"\x02{normalize_key(key)}", []).append(key)

    matches: list[SwiftKeyMatch] = []
    unmatched: list[SwiftUnmatched] = []
    seen_unmatched: set[tuple[pathlib.Path, str]] = set()

    for raw_file in files:
        path = pathlib.Path(raw_file)
        src = path.read_text(encoding="utf-8")
        for item in swift_literals(src):
            label = _context_label(item.context)
            if label in NON_KEY_LABELS:
                continue
            lit = item.literal
            if not lit.strip():
                continue
            localizing = is_localizing_context(item.context)

            if index is None:
                if localizing:
                    matches.append(
                        SwiftKeyMatch(
                            file=path,
                            line=item.line,
                            context=item.context or "-",
                            literal=lit,
                            keys=(lit,),
                        )
                    )
                continue

            lookup = f"\x02{lit}" if item.has_interpolation else lit
            found = index.get(lookup, [])
            if found:
                matches.append(
                    SwiftKeyMatch(
                        file=path,
                        line=item.line,
                        context=item.context or "-",
                        literal=lit,
                        keys=tuple(found),
                    )
                )
            else:
                why = skipped_map.get(lookup)
                if (why or localizing) and (path, lit) not in seen_unmatched:
                    seen_unmatched.add((path, lit))
                    unmatched.append(
                        SwiftUnmatched(
                            file=path,
                            line=item.line,
                            context=item.context or "-",
                            literal=lit,
                            reason=why,
                        )
                    )

    return matches, unmatched
