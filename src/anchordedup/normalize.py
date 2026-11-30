"""Canonicalisation of the fields that go into a fingerprint."""

from __future__ import annotations

import re
import unicodedata

# Legal-form suffixes that sellers add, drop or abbreviate freely.
_LEGAL_SUFFIXES = {
    "llp", "llc", "ltd", "limited", "inc", "incorporated", "corp",
    "corporation", "co", "company", "jsc", "ojsc", "pjsc", "plc", "gmbh",
    "ag", "sa", "sarl", "bv", "nv", "too", "ao", "oao", "ooo", "pte",
}


# Labels printed in front of an identifier ("BIN: ...", "TIN-...") that are not
# part of the identifier itself.
_ID_LABELS = ("BIN", "IIN", "TIN", "INN", "VAT", "TAXID", "REGNO", "NO")


def normalize_id(raw: str) -> str:
    """Business identifiers: keep only ASCII letters and digits, upper-case,
    and drop a leading scheme label.

    ``"BIN-1234 5678 9012"`` and ``"123456789012"`` map to the same value.
    """
    s = unicodedata.normalize("NFKC", raw)
    s = re.sub(r"[^0-9A-Za-z]", "", s).upper()
    for label in _ID_LABELS:
        if s.startswith(label) and len(s) > len(label) and s[len(label)].isdigit():
            return s[len(label):]
    return s


def normalize_name(raw: str) -> str:
    """Company names: case-fold, strip accents and punctuation, drop legal suffixes."""
    s = unicodedata.normalize("NFKD", raw)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\s]", " ", s)
    tokens = [t for t in s.split() if t not in _LEGAL_SUFFIXES]
    return " ".join(tokens)


def party_key(raw_id: str, raw_name: str) -> str:
    """Stable key for a party: the registered identifier if present, else the name."""
    nid = normalize_id(raw_id)
    return f"id:{nid}" if nid else f"name:{normalize_name(raw_name)}"
