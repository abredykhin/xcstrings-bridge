"""iOS format specifier tokenizer, validator, Android rewriter, and XML escaper."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from . import CatalogError


@dataclass(frozen=True)
class TextToken:
    value: str


@dataclass(frozen=True)
class PercentToken:
    pass


@dataclass(frozen=True)
class ArgToken:
    pos: int | None
    kind: str  # "s", "d", or "f"
    format_spec: str = ""


@dataclass(frozen=True)
class SubToken:
    name: str
    pos: int | None = None


Token = TextToken | PercentToken | ArgToken | SubToken

# Matches iOS / Apple String Catalog format specifiers:
#   %%                 literal percent
#   %[n$]#@name@       substitution reference (optional explicit position)
#   %[n$]@             object / string
#   %[n$][flags][w][len][diu]  integer (hh, h, ll, l, q, z stripped for Android)
#   %[n$][flags][w][.p][l]f    floating point (optional 'l' stripped for Android)
SPEC_RE = re.compile(
    r"%%"
    r"|%(?:(?P<sub_pos>\d+)\$)?#@(?P<sub>\w+)@"
    r"|%(?:(?P<pos>\d+)\$)?"
    r"(?:"
    r"(?P<obj>@)"
    r"|(?P<int_fmt>[+\-0#]*\d*)(?:hh|h|ll|l|q|z)?(?P<int>[diu])"
    r"|(?P<flt_fmt>[+\-0#]*\d*(?:\.\d+)?)l?(?P<flt>f)"
    r")"
)

KOTLIN_TYPES: dict[str, str] = {
    "s": "String",
    "d": "Int/Long",
    "f": "Double",
}


def tokenize(value: str) -> list[Token]:
    """Split an iOS format string into text, percent, argument, and substitution tokens."""
    tokens: list[Token] = []
    last = 0
    for match in SPEC_RE.finditer(value):
        if match.start() > last:
            tokens.append(TextToken(value[last : match.start()]))
        if match.group(0) == "%%":
            tokens.append(PercentToken())
        elif match.group("sub"):
            sub_pos = int(match.group("sub_pos")) if match.group("sub_pos") else None
            tokens.append(SubToken(match.group("sub"), pos=sub_pos))
        else:
            pos = int(match.group("pos")) if match.group("pos") else None
            if match.group("obj"):
                tokens.append(ArgToken(pos=pos, kind="s", format_spec=""))
            elif match.group("int"):
                tokens.append(ArgToken(pos=pos, kind="d", format_spec=match.group("int_fmt") or ""))
            else:
                tokens.append(ArgToken(pos=pos, kind="f", format_spec=match.group("flt_fmt") or ""))
        last = match.end()
    if last < len(value):
        tokens.append(TextToken(value[last:]))
    return tokens


def has_args(tokens: Sequence[Token]) -> bool:
    """Return True if the token sequence contains at least one argument or substitution."""
    return any(isinstance(t, (ArgToken, SubToken)) for t in tokens)


def has_stray_percent(tokens: Sequence[Token]) -> bool:
    """Return True if any literal text token contains an unescaped '%'."""
    return any(isinstance(t, TextToken) and "%" in t.value for t in tokens)


def number_args(
    tokens: Sequence[Token],
    sub_positions: Mapping[str, int] | None = None,
) -> list[Token]:
    """Assign explicit 1-based positions to every ArgToken.

    Raises CatalogError if numbered and unnumbered specifiers are mixed, if an
    explicit position is < 1, if a substitution is undefined, or if unnumbered
    specifiers disagree with a substitution's argNum.
    """
    subs = sub_positions or {}
    numbered = [t for t in tokens if isinstance(t, ArgToken) and t.pos is not None]
    unnumbered = [t for t in tokens if isinstance(t, ArgToken) and t.pos is None]
    if numbered and unnumbered:
        raise CatalogError("mixes numbered and unnumbered specifiers")

    out: list[Token] = []
    slot = 0
    for token in tokens:
        if isinstance(token, ArgToken):
            slot += 1
            pos = token.pos if token.pos is not None else slot
            if pos < 1:
                raise CatalogError(f"argument position must be >= 1, got {pos}")
            out.append(ArgToken(pos=pos, kind=token.kind, format_spec=token.format_spec))
        elif isinstance(token, SubToken):
            slot += 1
            if token.name not in subs:
                raise CatalogError(f"references undefined substitution %#@{token.name}@")
            if token.pos is not None and token.pos != subs[token.name]:
                raise CatalogError(
                    f"substitution %{token.pos}$#@{token.name}@ disagrees with argNum {subs[token.name]}"
                )
            if unnumbered and subs[token.name] != slot:
                raise CatalogError(
                    f"unnumbered specifiers around %#@{token.name}@ do not line up with argNum {subs[token.name]}"
                )
            out.append(token)
        else:
            out.append(token)
    return out


def extract_signature(
    token_lists: Iterable[Sequence[Token]],
    *,
    selector: int | None = None,
) -> dict[int, str]:
    """Build a position -> type ('s'/'d'/'f') map across token lists; raise on type conflict."""
    sig: dict[int, str] = {selector: "d"} if selector is not None else {}
    for tokens in token_lists:
        for token in tokens:
            if isinstance(token, ArgToken):
                if token.pos is None:
                    raise CatalogError("cannot build signature from unnumbered arguments")
                existing = sig.setdefault(token.pos, token.kind)
                if existing != token.kind:
                    raise CatalogError(
                        f"argument {token.pos} is used as both %{existing} and %{token.kind}"
                    )
    return sig


def to_android_format(tokens: Sequence[Token], *, positional: bool) -> str:
    """Render numbered tokens into an Android Java/Formatter format string."""
    parts: list[str] = []
    for token in tokens:
        if isinstance(token, TextToken):
            parts.append(token.value)
        elif isinstance(token, PercentToken):
            parts.append("%%")
        elif isinstance(token, ArgToken):
            if positional:
                if token.pos is None:
                    raise CatalogError("positional Android formatting requires numbered arguments")
                pos_prefix = f"{token.pos}$"
            else:
                pos_prefix = ""
            parts.append(f"%{pos_prefix}{token.format_spec}{token.kind}")
        elif isinstance(token, SubToken):
            raise CatalogError(f"unexpanded substitution %#@{token.name}@")
    return "".join(parts)


def escape_android_xml(text: str) -> str:
    """Escape text for an Android XML <string> or <item> body.

    Wraps the value in double quotes when leading, trailing, or consecutive
    whitespace would otherwise be collapsed by aapt2.
    """
    for ch in text:
        if ord(ch) < 0x20 and ch not in ("\n", "\t"):
            raise CatalogError(f"contains control character U+{ord(ch):04X}")

    needs_quotes = bool(re.search(r"^\s|\s$|\s\s", text))
    out = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("'", "\\'")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    if out[:1] in ("@", "?"):
        out = "\\" + out
    return f'"{out}"' if needs_quotes else out
