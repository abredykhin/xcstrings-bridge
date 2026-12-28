"""Compile Xcode String Catalogs (.xcstrings) into Android XML string resources."""

from __future__ import annotations

import json
import pathlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from . import CatalogError
from .naming import resource_name
from .plurals import (
    QUANTITY_ORDER,
    android_values_dir,
    canonicalize_locale,
    plural_rule_for,
)
from .specifiers import (
    ArgToken,
    KOTLIN_TYPES,
    SPEC_RE,
    SubToken,
    TextToken,
    Token,
    escape_android_xml,
    extract_signature,
    has_args,
    has_stray_percent,
    number_args,
    to_android_format,
    tokenize,
)

DEFAULT_OUT_FILENAME = "catalog_strings.xml"


@dataclass
class Form:
    """One locale's parsed value: either a single token sequence or plural quantity map."""

    tokens: list[Token] | None = None
    items: dict[str, list[Token]] | None = None
    selector: int | None = None

    @property
    def plural(self) -> bool:
        return self.items is not None

    def all_tokens(self) -> list[list[Token]]:
        if self.items is not None:
            return list(self.items.values())
        return [self.tokens or []]


@dataclass
class Entry:
    """A validated, normalized catalog entry ready for Android XML rendering."""

    key: str
    name: str
    translatable: bool = True
    forms: dict[str, Form] = field(default_factory=dict)
    signature: dict[int, str] = field(default_factory=dict)
    selector: int | None = None
    literal: bool = False
    notes: list[tuple[str, str]] = field(default_factory=list)

    @property
    def plural(self) -> bool:
        return any(form.plural for form in self.forms.values())


@dataclass(frozen=True)
class LocaleCounts:
    """Number of strings and plurals rendered for a single locale."""

    locale: str
    android_dir: str
    strings: int
    plurals: int


@dataclass(frozen=True)
class LocaleCoverage:
    """Per-locale translation coverage summary."""

    locale: str
    android_dir: str
    strings: int
    plurals: int
    missing: int
    coverage_pct: float


def read_form(loc: Mapping[str, object]) -> Form:
    """Parse one .xcstrings localization dictionary into a Form."""
    if "variations" in loc:
        variations = loc["variations"]
        if not isinstance(variations, dict) or set(variations) != {"plural"}:
            keys = ",".join(sorted(variations)) if isinstance(variations, dict) else "invalid"
            raise CatalogError(f"has unsupported variations {keys}")
        items: dict[str, list[Token]] = {}
        for quantity, payload in variations["plural"].items():
            value = payload["stringUnit"]["value"]
            items[quantity] = number_args(tokenize(value))
        return Form(items=items)

    string_unit = loc.get("stringUnit")
    if not isinstance(string_unit, dict) or "value" not in string_unit:
        raise CatalogError("missing stringUnit.value")
    value = str(string_unit["value"])
    subs = loc.get("substitutions")
    if not subs:
        return Form(tokens=tokenize(value))
    if not isinstance(subs, dict):
        raise CatalogError("invalid substitutions object")

    plural_subs = [
        name for name, sub in subs.items() if isinstance(sub, dict) and "plural" in sub.get("variations", {})
    ]
    if len(plural_subs) != len(subs):
        raise CatalogError("has a non-plural substitution")
    if len(plural_subs) > 1:
        raise CatalogError("MULTI_PLURAL")

    sub_name = plural_subs[0]
    sub = subs[sub_name]
    argnum = int(sub["argNum"])
    spec_str = "%" + str(sub.get("formatSpecifier", "lld"))
    match = SPEC_RE.fullmatch(spec_str)
    if not match or not match.group("int"):
        raise CatalogError(f"plural substitution {sub_name} is not an integer")

    outer = number_args(tokenize(value), {sub_name: argnum})
    items = {}
    for quantity, payload in sub["variations"]["plural"].items():
        inner_text = str(payload["stringUnit"]["value"])
        inner: list[Token] = []
        for piece in tokenize(inner_text.replace("%arg", "\x00")):
            if isinstance(piece, TextToken) and "\x00" in piece.value:
                chunks = piece.value.split("\x00")
                for idx, chunk in enumerate(chunks):
                    if idx:
                        inner.append(ArgToken(pos=argnum, kind="d", format_spec=""))
                    if chunk:
                        inner.append(TextToken(chunk))
            else:
                inner.append(piece)
        inner = number_args(inner)
        expanded: list[Token] = []
        for token in outer:
            if isinstance(token, SubToken) and token.name == sub_name:
                expanded.extend(inner)
            else:
                expanded.append(token)
        items[quantity] = expanded
    return Form(items=items, selector=argnum)


def read_android_xml_names(path: pathlib.Path) -> dict[str, set[str]]:
    """Read existing <string> and <plurals> resource names from an Android XML file."""
    names: dict[str, set[str]] = {"string": set(), "plurals": set()}
    if path.exists():
        root = ET.parse(str(path)).getroot()
        for elem in root:
            if elem.tag in names and elem.get("name"):
                names[elem.tag].add(elem.get("name", ""))
    return names


class Catalog:
    """In-memory representation of a validated Xcode String Catalog."""

    def __init__(
        self,
        path: pathlib.Path,
        *,
        locales: Sequence[str] | None = None,
    ) -> None:
        self.path = pathlib.Path(path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "strings" not in data:
            raise CatalogError(f"{self.path} is not a valid .xcstrings catalog")

        self.source_language: str = canonicalize_locale(str(data.get("sourceLanguage", "en")))
        self.locales: list[str] = self._resolve_locales(data, locales)
        self.locale_dirs: dict[str, str] = {
            lang: android_values_dir(lang, source_language=self.source_language)
            for lang in self.locales
        }
        self.entries: list[Entry] = []
        self.by_key: dict[str, Entry] = {}
        self.skipped: list[tuple[str, str]] = []
        self.errors: list[tuple[str, str]] = []

        seen_names: dict[str, str] = {}
        strings = data.get("strings", {})
        for key in sorted(strings):
            raw = strings[key]
            if not key.strip():
                self.skipped.append((key, "empty key"))
                continue
            name = resource_name(key)
            if name in seen_names:
                self.errors.append(
                    (key, f"resource name {name} collides with key {seen_names[name]!r}")
                )
                continue
            seen_names[name] = key
            try:
                entry = self._build_entry(key, name, raw if isinstance(raw, dict) else {})
            except CatalogError as exc:
                if str(exc) == "MULTI_PLURAL":
                    self.skipped.append((key, "two or more plural substitutions in one string"))
                else:
                    self.errors.append((key, str(exc)))
                continue
            self.entries.append(entry)
            self.by_key[key] = entry

    def _resolve_locales(
        self,
        data: Mapping[str, object],
        explicit_locales: Sequence[str] | None,
    ) -> list[str]:
        if explicit_locales is not None:
            ordered = [self.source_language]
            for loc in explicit_locales:
                canon = canonicalize_locale(loc)
                if canon not in ordered:
                    ordered.append(canon)
            return ordered

        discovered: set[str] = set()
        strings = data.get("strings", {})
        if isinstance(strings, dict):
            for raw in strings.values():
                if not isinstance(raw, dict):
                    continue
                locs = raw.get("localizations", {})
                if isinstance(locs, dict):
                    for lang in locs:
                        discovered.add(canonicalize_locale(str(lang)))
        discovered.discard(self.source_language)
        return [self.source_language] + sorted(discovered)

    def _build_entry(self, key: str, name: str, raw: Mapping[str, object]) -> Entry:
        entry = Entry(key=key, name=name)
        entry.translatable = raw.get("shouldTranslate", True) is not False

        raw_locs = raw.get("localizations", {})
        locs: dict[str, dict[str, object]] = {}
        if isinstance(raw_locs, dict):
            for lang_key, payload in raw_locs.items():
                if isinstance(payload, dict):
                    locs[canonicalize_locale(str(lang_key))] = payload

        forms: dict[str, Form] = {}
        for lang in self.locales:
            loc = locs.get(lang)
            if lang != self.source_language and (loc is None or not entry.translatable):
                continue
            if loc is None:
                forms[lang] = Form(tokens=tokenize(key))
                continue
            try:
                forms[lang] = read_form(loc)
            except CatalogError as exc:
                if str(exc) == "MULTI_PLURAL" or lang == self.source_language:
                    raise
                entry.notes.append((lang, f"dropped: {exc}"))

        source = forms[self.source_language]
        entry.literal = False if source.plural else not has_args(source.tokens or [])

        if entry.literal:
            for lang, form in forms.items():
                if form.plural:
                    if lang == self.source_language:
                        raise CatalogError("plural without arguments")
                    entry.notes.append((lang, "dropped: plural translation of a string with no arguments"))
                    continue
                raw_loc = locs.get(lang) or {}
                raw_unit = raw_loc.get("stringUnit") if isinstance(raw_loc, dict) else None
                raw_value = str(raw_unit.get("value", key)) if isinstance(raw_unit, dict) else key
                if has_args(form.tokens or []) or "%%" in raw_value:
                    entry.notes.append(
                        (lang, "has format specifiers in a string with no arguments; kept as literal text")
                    )
                entry.forms[lang] = Form(tokens=[TextToken(raw_value)])
            self._validate_xml_escapable(entry)
            return entry

        # Formatted string: validate source language signature first.
        try:
            if not source.plural:
                source.tokens = number_args(source.tokens or [])
            for toks in source.all_tokens():
                if has_stray_percent(toks):
                    raise CatalogError("has a lone '%' alongside format arguments; write it as %%")
            entry.signature = extract_signature(source.all_tokens(), selector=source.selector)
        except CatalogError as exc:
            raise CatalogError(f"{self.source_language}: {exc}") from exc

        expected = set(range(1, len(entry.signature) + 1))
        if set(entry.signature) != expected:
            raise CatalogError(
                f"{self.source_language}: argument positions {sorted(entry.signature)} are not 1..{len(expected)}"
            )
        entry.forms[self.source_language] = source

        for lang, form in forms.items():
            if lang == self.source_language:
                continue
            try:
                if not form.plural:
                    form.tokens = number_args(form.tokens or [])
                for toks in form.all_tokens():
                    if has_stray_percent(toks):
                        raise CatalogError("has a lone '%' alongside format arguments")
                sig = extract_signature(form.all_tokens(), selector=form.selector)
                for pos, kind in sig.items():
                    if pos not in entry.signature:
                        raise CatalogError(
                            f"uses argument {pos}, which {self.source_language} does not have"
                        )
                    if entry.signature[pos] != kind:
                        raise CatalogError(
                            f"argument {pos} is %{kind} but {self.source_language} has %{entry.signature[pos]}"
                        )
            except CatalogError as exc:
                entry.notes.append((lang, f"dropped: {exc}"))
                continue
            entry.forms[lang] = form

        self._resolve_selector(entry)
        self._normalize_plurals(entry)
        self._validate_xml_escapable(entry)
        return entry

    def _resolve_selector(self, entry: Entry) -> None:
        if not entry.plural:
            return
        int_positions = [pos for pos, kind in entry.signature.items() if kind == "d"]
        for lang in list(entry.forms):
            form = entry.forms[lang]
            if not form.plural:
                continue
            sel = form.selector
            if sel is None:
                if len(int_positions) != 1:
                    msg = f"plural variation with {len(int_positions)} integer arguments; cannot tell which one selects"
                    if lang == self.source_language:
                        raise CatalogError(msg)
                    entry.notes.append((lang, f"dropped: {msg}"))
                    del entry.forms[lang]
                    continue
                sel = int_positions[0]
            if entry.selector is None:
                entry.selector = sel
            elif entry.selector != sel:
                msg = f"plural selects on argument {sel}, another locale on {entry.selector}"
                if lang == self.source_language:
                    raise CatalogError(msg)
                entry.notes.append((lang, f"dropped: {msg}"))
                del entry.forms[lang]

        if entry.selector is None:
            raise CatalogError("plural lost its selector")
        if entry.signature.get(entry.selector) != "d":
            raise CatalogError(f"plural selector argument {entry.selector} is not an integer")

    def _normalize_plurals(self, entry: Entry) -> None:
        if not entry.plural:
            return
        for lang in list(entry.forms):
            form = entry.forms[lang]
            rule = plural_rule_for(lang)
            if not form.plural:
                entry.forms[lang] = Form(
                    items={q: list(form.tokens or []) for q in QUANTITY_ORDER if q in rule.required},
                    selector=entry.selector,
                )
                continue
            assert form.items is not None
            if "other" not in form.items:
                msg = "plural has no 'other' category"
                if lang == self.source_language:
                    raise CatalogError(f"{lang}: {msg}")
                entry.notes.append((lang, f"dropped: {msg}"))
                del entry.forms[lang]
                continue
            normalized: dict[str, list[Token]] = {}
            for quantity, toks in form.items.items():
                if quantity in rule.allowed:
                    normalized[quantity] = toks
                else:
                    entry.notes.append(
                        (lang, f"plural category '{quantity}' does not exist for {lang} on Android; dropped")
                    )
            missing = [q for q in QUANTITY_ORDER if q in rule.required and q not in normalized]
            if missing:
                entry.notes.append(
                    (lang, f"plural lacks {','.join(missing)}; filled from 'other' as Android would")
                )
                for q in missing:
                    normalized[q] = normalized["other"]
            entry.forms[lang] = Form(items=normalized, selector=entry.selector)

    def _validate_xml_escapable(self, entry: Entry) -> None:
        positional = len(entry.signature) > 1
        for lang, form in entry.forms.items():
            if entry.plural:
                assert form.items is not None
                for toks in form.items.values():
                    escape_android_xml(to_android_format(toks, positional=positional))
            elif entry.literal:
                assert form.tokens is not None
                first = form.tokens[0]
                assert isinstance(first, TextToken)
                escape_android_xml(first.value)
            else:
                assert form.tokens is not None
                escape_android_xml(to_android_format(form.tokens, positional=positional))

    def check_android_only_collisions(self, android_only_path: pathlib.Path) -> list[tuple[str, str]]:
        """Check whether any compiled resource name collides with an existing Android-only XML file."""
        clash = read_android_xml_names(android_only_path)
        taken = clash["string"] | clash["plurals"]
        collisions: list[tuple[str, str]] = []
        for entry in self.entries:
            if entry.name in taken:
                collisions.append(
                    (entry.key, f"resource name {entry.name} is already defined in {android_only_path}")
                )
        return collisions

    def render_locale(self, lang: str) -> tuple[str, int, int]:
        """Render the Android XML document for one locale. Pure and idempotent."""
        canon = canonicalize_locale(lang)
        lines = [
            '<?xml version="1.0" encoding="utf-8"?>',
            f"<!-- Generated by xcstrings-bridge from {self.path.name}. Do not edit. -->",
            "<resources>",
        ]
        n_strings = 0
        n_plurals = 0
        for entry in sorted(self.entries, key=lambda e: e.name):
            form = entry.forms.get(canon)
            if form is None:
                continue
            attrs = ""
            if canon == self.source_language and not entry.translatable:
                attrs += ' translatable="false"'
            positional = len(entry.signature) > 1

            if entry.plural:
                assert form.items is not None
                lines.append(f'    <plurals name="{entry.name}"{attrs}>')
                for quantity in QUANTITY_ORDER:
                    if quantity in form.items:
                        body = escape_android_xml(
                            to_android_format(form.items[quantity], positional=positional)
                        )
                        lines.append(f'        <item quantity="{quantity}">{body}</item>')
                lines.append("    </plurals>")
                n_plurals += 1
            else:
                assert form.tokens is not None
                if entry.literal:
                    first = form.tokens[0]
                    assert isinstance(first, TextToken)
                    if "%" in first.value:
                        attrs += ' formatted="false"'
                    body = escape_android_xml(first.value)
                else:
                    body = escape_android_xml(to_android_format(form.tokens, positional=positional))
                lines.append(f'    <string name="{entry.name}"{attrs}>{body}</string>')
                n_strings += 1

        lines.append("</resources>")
        return "\n".join(lines) + "\n", n_strings, n_plurals

    def render_all(self) -> dict[str, tuple[str, LocaleCounts]]:
        """Render every configured locale in memory, keyed by Android values-* folder name."""
        rendered: dict[str, tuple[str, LocaleCounts]] = {}
        for lang in self.locales:
            folder = self.locale_dirs[lang]
            xml, n_strings, n_plurals = self.render_locale(lang)
            rendered[folder] = (
                xml,
                LocaleCounts(
                    locale=lang,
                    android_dir=folder,
                    strings=n_strings,
                    plurals=n_plurals,
                ),
            )
        return rendered

    def write(
        self,
        out_dir: pathlib.Path,
        *,
        filename: str = DEFAULT_OUT_FILENAME,
    ) -> list[LocaleCounts]:
        """Write rendered Android XML files into out_dir/values*/filename."""
        out_root = pathlib.Path(out_dir)
        counts: list[LocaleCounts] = []
        for folder, (xml, locale_counts) in self.render_all().items():
            target_dir = out_root / folder
            target_dir.mkdir(parents=True, exist_ok=True)
            target_path = target_dir / filename
            tmp_path = target_dir / f".{filename}.tmp"
            tmp_path.write_text(xml, encoding="utf-8")
            tmp_path.replace(target_path)
            counts.append(locale_counts)
        return counts

    def describe_entry(self, entry: Entry) -> tuple[str, list[str]]:
        """Return ('string'|'plurals', formatted Kotlin argument descriptions)."""
        kind = "plurals" if entry.plural else "string"
        positional = len(entry.signature) > 1
        args: list[str] = []
        for pos in sorted(entry.signature):
            spec_kind = entry.signature[pos]
            spec = f"%{pos}${spec_kind}" if positional else f"%{spec_kind}"
            label = f"{pos}:{spec} {KOTLIN_TYPES[spec_kind]}"
            if pos == entry.selector:
                label += " (quantity)"
            args.append(label)
        return kind, args


def check_drift(
    catalog: Catalog,
    out_dir: pathlib.Path,
    *,
    filename: str = DEFAULT_OUT_FILENAME,
) -> list[str]:
    """Compare rendered XML against files currently on disk in out_dir."""
    out_root = pathlib.Path(out_dir)
    rendered = catalog.render_all()
    problems: list[str] = []

    for folder, (expected_xml, _) in sorted(rendered.items()):
        target = out_root / folder / filename
        if not target.exists():
            problems.append(f"missing generated file: {target}")
            continue
        actual_xml = target.read_text(encoding="utf-8")
        if actual_xml != expected_xml:
            problems.append(f"out-of-date generated file: {target}")

    if out_root.exists():
        expected_folders = set(rendered)
        for existing in sorted(out_root.glob(f"values*/{filename}")):
            folder = existing.parent.name
            if folder not in expected_folders:
                problems.append(f"stale generated file for unconfigured locale: {existing}")

    return problems


def check_android_references(
    catalog: Catalog,
    android_src: pathlib.Path,
    *,
    android_only: pathlib.Path | None = None,
    ref_prefix: str = "R",
) -> list[str]:
    """Verify Kotlin/Java resource references (e.g. R.string.* / R.plurals.*) resolve."""
    known = read_android_xml_names(android_only) if android_only else {"string": set(), "plurals": set()}
    for entry in catalog.entries:
        known["plurals" if entry.plural else "string"].add(entry.name)

    ref_re = re.compile(rf"\b{re.escape(ref_prefix)}\.(string|plurals)\.([A-Za-z0-9_]+)")
    root = pathlib.Path(android_src)
    problems: list[str] = []
    source_files = sorted(
        list(root.glob("**/src/**/*.kt")) + list(root.glob("**/src/**/*.java"))
    )
    if not source_files:
        # Also allow pointing directly at a directory containing .kt / .java files.
        source_files = sorted(list(root.rglob("*.kt")) + list(root.rglob("*.java")))

    for path in source_files:
        if "build" in path.relative_to(root).parts:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in ref_re.finditer(line):
                kind, name = match.groups()
                if name not in known[kind]:
                    other = "plurals" if kind == "string" else "string"
                    hint = f" (it is {ref_prefix}.{other}.{name})" if name in known[other] else ""
                    problems.append(
                        f"{path}:{lineno}: {ref_prefix}.{kind}.{name} is not defined{hint}"
                    )
    return problems


def check_catalog(
    catalog: Catalog,
    *,
    out_dir: pathlib.Path | None = None,
    filename: str = DEFAULT_OUT_FILENAME,
    android_src: pathlib.Path | None = None,
    android_only: pathlib.Path | None = None,
    ref_prefix: str = "R",
    strict: bool = False,
) -> list[str]:
    """Run catalog integrity, parity, XML drift, and Android source reference checks."""
    problems: list[str] = []
    for key, msg in catalog.errors:
        problems.append(f"{json.dumps(key, ensure_ascii=False)}: {msg}")

    if android_only is not None:
        for key, msg in catalog.check_android_only_collisions(android_only):
            problems.append(f"{json.dumps(key, ensure_ascii=False)}: {msg}")

    if strict:
        for entry in catalog.entries:
            for lang, msg in entry.notes:
                problems.append(f"{json.dumps(entry.key, ensure_ascii=False)} [{lang}] {msg}")

    if out_dir is not None and not catalog.errors:
        problems.extend(check_drift(catalog, out_dir, filename=filename))

    if android_src is not None:
        problems.extend(
            check_android_references(
                catalog,
                android_src,
                android_only=android_only,
                ref_prefix=ref_prefix,
            )
        )

    return problems


def build_report(catalog: Catalog) -> list[LocaleCoverage]:
    """Compute per-locale string/plural counts, missing counts, and coverage percentage."""
    translatable = [e for e in catalog.entries if e.translatable]
    total_translatable = len(translatable)
    rows: list[LocaleCoverage] = []
    for lang in catalog.locales:
        present = [e for e in catalog.entries if lang in e.forms]
        n_plurals = sum(1 for e in present if e.plural)
        n_strings = len(present) - n_plurals
        if lang == catalog.source_language:
            missing = 0
            coverage = 100.0
        else:
            translated = sum(1 for e in translatable if lang in e.forms)
            missing = total_translatable - translated
            coverage = (translated / total_translatable * 100.0) if total_translatable else 100.0
        rows.append(
            LocaleCoverage(
                locale=lang,
                android_dir=catalog.locale_dirs[lang],
                strings=n_strings,
                plurals=n_plurals,
                missing=missing,
                coverage_pct=round(coverage, 1),
            )
        )
    return rows


def format_report(catalog: Catalog) -> str:
    """Format a human-readable locale coverage table plus skipped keys and notes."""
    rows = build_report(catalog)
    loc_w = max([len("locale")] + [len(r.locale) for r in rows])
    dir_w = max([len("android_dir")] + [len(r.android_dir) for r in rows])

    lines = [
        f"{'locale':<{loc_w}}  {'android_dir':<{dir_w}}  {'strings':>7}  {'plurals':>7}  {'missing':>7}  {'coverage':>8}"
    ]
    for r in rows:
        lines.append(
            f"{r.locale:<{loc_w}}  {r.android_dir:<{dir_w}}  {r.strings:>7d}  {r.plurals:>7d}  {r.missing:>7d}  {r.coverage_pct:>7.1f}%"
        )

    if catalog.skipped:
        lines.append(f"\nSkipped keys ({len(catalog.skipped)}):")
        for key, reason in catalog.skipped:
            lines.append(f"  {json.dumps(key, ensure_ascii=False)}: {reason}")

    notes = [(e.key, lang, msg) for e in catalog.entries for lang, msg in e.notes]
    if notes:
        lines.append(f"\nPer-locale notes ({len(notes)}):")
        for key, lang, msg in notes:
            lines.append(f"  {json.dumps(key, ensure_ascii=False)} [{lang}] {msg}")

    return "\n".join(lines)


def report_to_dict(catalog: Catalog) -> dict[str, object]:
    """Return a JSON-serializable coverage report dictionary."""
    rows = build_report(catalog)
    return {
        "source_language": catalog.source_language,
        "locales": [
            {
                "locale": r.locale,
                "android_dir": r.android_dir,
                "strings": r.strings,
                "plurals": r.plurals,
                "missing": r.missing,
                "coverage_pct": r.coverage_pct,
            }
            for r in rows
        ],
        "skipped": [{"key": k, "reason": why} for k, why in catalog.skipped],
        "notes": [
            {"key": e.key, "locale": lang, "message": msg}
            for e in catalog.entries
            for lang, msg in e.notes
        ],
        "errors": [{"key": k, "message": msg} for k, msg in catalog.errors],
    }
