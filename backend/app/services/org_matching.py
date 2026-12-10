"""Existing organisations whose name resembles a new sign-up's organisation.

Sign-up never shows the list of organisations (it would reveal who the
clients are), so "Acme Bagger" and "ACME Bagger B.V." both get created and the
admin decides at approval whether they are the same.
"""
from __future__ import annotations

from difflib import SequenceMatcher
import re

# Legal forms and filler words that do not tell two organisations apart.
_NOISE_WORDS = {"bv", "nv", "vof", "cv", "holding", "groep", "group", "de", "het", "the"}
# Ratio at which two words count as the same; a typo ("delft" for "delf",
# 0.83) passes, a different word of similar length ("acme"/"alice", 0.67) does not.
WORD_SIMILARITY = 0.8


def normalise_company_name(name: str) -> str:
    """'ACME Bagger B.V.' -> 'acme bagger'."""
    words = re.sub(r"[^\w\s]", "", (name or "").lower()).split()
    return " ".join(word for word in words if word not in _NOISE_WORDS)


def is_similar(a: str, b: str) -> bool:
    """Every word of the shorter name resembles a word of the other.

    Compared word by word, since whole-name similarity is dominated by a shared
    trade word: "Acme Bagger" and "Alice Bagger" score 0.87 as strings.
    """
    left, right = normalise_company_name(a).split(), normalise_company_name(b).split()
    if not left or not right:
        return False
    shorter, longer = sorted((left, right), key=len)
    return all(
        any(SequenceMatcher(None, word, other).ratio() >= WORD_SIMILARITY for other in longer)
        for word in shorter
    )


def similar_companies(name: str, companies: list[dict], exclude_id: str | None = None) -> list[dict]:
    """The organisations in `companies` ({id, name}) whose name resembles `name`."""
    return [
        {"id": company["id"], "name": company["name"]}
        for company in companies
        if company["id"] != exclude_id and is_similar(name, company["name"])
    ]
