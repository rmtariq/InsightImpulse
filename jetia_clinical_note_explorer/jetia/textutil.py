"""Text normalization that preserves negation and rejects fuzzy replacement."""

from __future__ import annotations

import re

NEGATION_TOKENS = frozenset(
    {"tidak", "tiada", "bukan", "tanpa", "belum", "jangan", "tak", "xde"}
)

_WS = re.compile(r"\s+")
_TOKEN = re.compile(r"\w+", flags=re.UNICODE)


def casefold_ws(text: str | None) -> str:
    if text is None:
        return ""
    return _WS.sub(" ", str(text).replace("\u00a0", " ")).strip().casefold()


def tokens(text: str | None) -> list[str]:
    return _TOKEN.findall(casefold_ws(text))


def negation_tokens_in(text: str | None) -> set[str]:
    return {tok for tok in tokens(text) if tok in NEGATION_TOKENS}


def drops_negation(variant: str, canonical: str) -> bool:
    """True when a negated phrase would be replaced by text that is no longer negated.

    An abbreviation of a negation may change, for example 'tak' to 'tidak'.
    The canonical form must still contain a negation token.
    """
    if not negation_tokens_in(variant):
        return False
    return not negation_tokens_in(canonical)


def entry_rejection_reason(variant: str, canonical: str) -> str | None:
    variant_n = casefold_ws(variant)
    canonical_n = casefold_ws(canonical)
    if not variant_n or not canonical_n:
        return "Varian dan istilah standard tidak boleh kosong."
    if variant_n == canonical_n:
        return "Varian dan istilah standard adalah sama."
    if drops_negation(variant_n, canonical_n):
        return (
            "Entri ini membuang penafian (contohnya tidak / tiada). "
            "Ia tidak boleh diluluskan atau digunakan."
        )
    return None


def apply_dictionary(text: str | None, entries: list[tuple[str, str]] | None) -> str:
    """Replace only exact approved phrases. Never use spelling similarity.

    Negation tokens stay in place. Entries that would drop a negation are skipped.
    """
    out = casefold_ws(text)
    if not out or not entries:
        return out
    usable: list[tuple[str, str]] = []
    for variant, canonical in entries:
        reason = entry_rejection_reason(variant, canonical)
        if reason:
            continue
        usable.append((casefold_ws(variant), casefold_ws(canonical)))
    usable.sort(key=lambda item: len(item[0]), reverse=True)
    for variant, canonical in usable:
        pattern = re.compile(rf"(?<!\w){re.escape(variant)}(?!\w)", flags=re.UNICODE)
        out = pattern.sub(canonical, out)
    return _WS.sub(" ", out).strip()


def preserve_original(text: str | None) -> str:
    """Light cleanup that keeps original casing, punctuation and negation."""
    if text is None:
        return ""
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in str(text).splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines).strip()
