"""CLDR cardinal plural rules and Apple-to-Android BCP-47 values-* directory mapping."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

QUANTITY_ORDER: tuple[str, ...] = ("zero", "one", "two", "few", "many", "other")
_VALID_QUANTITIES: frozenset[str] = frozenset(QUANTITY_ORDER)


@dataclass(frozen=True)
class PluralRule:
    """Required and allowed CLDR cardinal plural categories for Android <plurals>."""

    required: frozenset[str]
    allowed: frozenset[str]


_ONE_OTHER = PluralRule(frozenset({"one", "other"}), frozenset({"one", "other"}))
_ROMANCE_MANY = PluralRule(frozenset({"one", "other"}), frozenset({"one", "many", "other"}))
_EAST_SLAVIC = PluralRule(
    frozenset({"one", "few", "many", "other"}),
    frozenset({"one", "few", "many", "other"}),
)
_WEST_SLAVIC_DECIMAL = PluralRule(
    frozenset({"one", "few", "other"}),
    frozenset({"one", "few", "many", "other"}),
)
_ONE_FEW_OTHER = PluralRule(frozenset({"one", "few", "other"}), frozenset({"one", "few", "other"}))
_OTHER_ONLY = PluralRule(frozenset({"other"}), frozenset({"other"}))
_ALL_SIX = PluralRule(_VALID_QUANTITIES, _VALID_QUANTITIES)

# Built-in CLDR cardinal rules for common App Store and Google Play languages.
CLDR_PLURAL_RULES: dict[str, PluralRule] = {
    # Germanic, Nordic, and other two-form languages
    "en": _ONE_OTHER,
    "de": _ONE_OTHER,
    "nl": _ONE_OTHER,
    "sv": _ONE_OTHER,
    "da": _ONE_OTHER,
    "nb": _ONE_OTHER,
    "no": _ONE_OTHER,
    "nn": _ONE_OTHER,
    "fi": _ONE_OTHER,
    "et": _ONE_OTHER,
    "el": _ONE_OTHER,
    "hu": _ONE_OTHER,
    "bg": _ONE_OTHER,
    "tr": _ONE_OTHER,
    "he": _ONE_OTHER,
    "iw": _ONE_OTHER,
    "hi": _ONE_OTHER,
    "fil": _ONE_OTHER,
    "tl": _ONE_OTHER,
    "ca": _ROMANCE_MANY,
    # Romance languages (CLDR allows optional 'many' for millions)
    "es": _ROMANCE_MANY,
    "fr": _ROMANCE_MANY,
    "it": _ROMANCE_MANY,
    "pt": _ROMANCE_MANY,
    # Slavic and Baltic languages
    "ru": _EAST_SLAVIC,
    "uk": _EAST_SLAVIC,
    "be": _EAST_SLAVIC,
    "pl": _EAST_SLAVIC,
    "cs": _WEST_SLAVIC_DECIMAL,
    "sk": _WEST_SLAVIC_DECIMAL,
    "lt": _WEST_SLAVIC_DECIMAL,
    "hr": _ONE_FEW_OTHER,
    "sr": _ONE_FEW_OTHER,
    "bs": _ONE_FEW_OTHER,
    "ro": _ONE_FEW_OTHER,
    "sl": PluralRule(
        frozenset({"one", "two", "few", "other"}),
        frozenset({"one", "two", "few", "other"}),
    ),
    "lv": PluralRule(
        frozenset({"zero", "one", "other"}),
        frozenset({"zero", "one", "other"}),
    ),
    # East and Southeast Asian languages (single cardinal form)
    "ja": _OTHER_ONLY,
    "ko": _OTHER_ONLY,
    "zh": _OTHER_ONLY,
    "zh-Hans": _OTHER_ONLY,
    "zh-Hant": _OTHER_ONLY,
    "vi": _OTHER_ONLY,
    "th": _OTHER_ONLY,
    "id": _OTHER_ONLY,
    "in": _OTHER_ONLY,
    "ms": _OTHER_ONLY,
    "my": _OTHER_ONLY,
    "km": _OTHER_ONLY,
    "lo": _OTHER_ONLY,
    # Arabic, Welsh, Irish
    "ar": _ALL_SIX,
    "cy": _ALL_SIX,
    "ga": PluralRule(
        frozenset({"one", "two", "few", "many", "other"}),
        frozenset({"one", "two", "few", "many", "other"}),
    ),
}

_FALLBACK_RULE = PluralRule(frozenset({"other"}), _VALID_QUANTITIES)


def canonicalize_locale(locale: str) -> str:
    """Normalize a BCP-47 locale tag (separators and subtag casing)."""
    raw = locale.strip().replace("_", "-")
    if not raw:
        raise ValueError("locale cannot be empty")
    parts = [p for p in raw.split("-") if p]
    if not parts:
        raise ValueError("locale cannot be empty")

    normalized: list[str] = [parts[0].lower()]
    for subtag in parts[1:]:
        if len(subtag) == 4 and subtag.isalpha():
            normalized.append(subtag.title())
        elif (len(subtag) == 2 and subtag.isalpha()) or (len(subtag) == 3 and subtag.isdigit()):
            normalized.append(subtag.upper())
        else:
            normalized.append(subtag.lower())
    return "-".join(normalized)


def plural_rule_for(locale: str) -> PluralRule:
    """Return the CLDR cardinal PluralRule for a locale, falling back through parent subtags."""
    canon = canonicalize_locale(locale)
    parts = canon.split("-")
    for end in range(len(parts), 0, -1):
        candidate = "-".join(parts[:end])
        if candidate in CLDR_PLURAL_RULES:
            return CLDR_PLURAL_RULES[candidate]
    return _FALLBACK_RULE


def android_values_dir(locale: str, *, source_language: str = "en") -> str:
    """Map an Apple/BCP-47 locale tag to its Android res/values-* directory name.

    Examples:
        en (source) -> values
        es          -> values-es
        pt-BR       -> values-pt-rBR
        es-MX       -> values-es-rMX
        zh-Hans     -> values-b+zh+Hans
        zh-Hant-TW  -> values-b+zh+Hant+TW
        es-419      -> values-b+es+419
        fil         -> values-b+fil
    """
    canon = canonicalize_locale(locale)
    canon_source = canonicalize_locale(source_language)
    if canon == canon_source:
        return "values"

    parts = canon.split("-")
    lang = parts[0]
    if len(parts) == 1:
        if len(lang) == 2 and lang.isalpha():
            return f"values-{lang}"
        return f"values-b+{lang}"

    if len(parts) == 2:
        second = parts[1]
        if len(lang) == 2 and lang.isalpha() and len(second) == 2 and second.isalpha():
            return f"values-{lang}-r{second}"
        return f"values-b+{lang}+{second}"

    return "values-b+" + "+".join(parts)


def validate_plural_quantities(
    locale: str,
    quantities: Iterable[str],
) -> tuple[list[str], list[str]]:
    """Compare supplied plural quantities against a locale's CLDR rule.

    Returns (missing_required, disallowed) ordered consistently.
    """
    rule = plural_rule_for(locale)
    present = set(quantities)
    missing = [q for q in QUANTITY_ORDER if q in rule.required and q not in present]
    disallowed = [q for q in QUANTITY_ORDER if q in present and q not in rule.allowed]
    unknown = sorted(q for q in present if q not in _VALID_QUANTITIES)
    return missing, disallowed + unknown
