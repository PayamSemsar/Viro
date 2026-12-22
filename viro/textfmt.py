"""Persian text and number formatting helpers (no Qt dependency)."""

from __future__ import annotations

from typing import Optional

_PERSIAN_DIGITS = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")


def fa_digits(value: object) -> str:
    """Replace ASCII digits with Persian digits."""
    return str(value).translate(_PERSIAN_DIGITS)


def fa_number(value: Optional[float], decimals: int = 0) -> str:
    """Format a number with thousands separators and Persian digits."""
    if value is None:
        return "—"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return "—"
    if f != f:  # NaN
        return "—"
    if decimals <= 0:
        text = f"{f:,.0f}"
    else:
        text = f"{f:,.{decimals}f}"
    return fa_digits(text)


def fa_pct(value: Optional[float], decimals: int = 1, signed: bool = True) -> str:
    """Format a percentage value (already in percent units) with Persian digits."""
    if value is None:
        return "—"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return "—"
    if f != f:
        return "—"
    sign = "+" if (signed and f > 0) else ""
    text = f"{sign}{f:,.{decimals}f}٪"
    return fa_digits(text)


def normalize_fa(text: str) -> str:
    """Normalize Persian/Arabic characters for robust symbol comparison."""
    if not text:
        return ""
    replacements = {
        "ي": "ی",
        "ك": "ک",
        "ۀ": "ه",
        "ة": "ه",
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ؤ": "و",
        "\u200c": " ",  # ZWNJ
        "\u200f": " ",
        "\u200e": " ",
    }
    out = []
    for ch in text:
        out.append(replacements.get(ch, ch))
    return " ".join("".join(out).split()).strip()
