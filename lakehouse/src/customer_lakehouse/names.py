"""Comparing the names of insurers as people type them. Plain Python, so it can be tested alone."""

import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz
from rapidfuzz.distance import OSA

SHORT_FORMS = {
    "forsikr": "forsikring", "forsakr": "forsakring", "vers": "versicherung", "sachvers": "sachversicherung",
    "lebensvers": "lebensversicherung", "ins": "insurance", "assur": "assurance", "mut": "mutual", "co": "company",
}  # fmt: skip
LEGAL_FORMS = frozenset({"as", "asa", "ab", "ag", "se", "gmbh", "plc", "ltd", "limited", "inc", "corp", "company"})
# Words that say life insurance. A life insurer is another company than its sister with the same name.
LIFE = frozenset({"liv", "livsforsikring", "livforsakring", "leben", "lebensversicherung", "life"})
TRADE = frozenset({
    "forsikring", "forsakring", "versicherung", "sachversicherung", "sach", "insurance", "assurance", "mutual",
    "casualty",
})  # fmt: skip
SHORTEST_FUZZY = 6


@dataclass(frozen=True, slots=True)
class NameParts:
    """The proper name, and whether the company sells life insurance."""

    stem: str
    life: bool


def parts_of(name: str) -> NameParts:
    plain = "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))
    plain = plain.replace("ø", "o").replace("ß", "ss").replace("æ", "ae")
    words = re.findall(r"[a-z0-9]+", re.sub(r"\(.*?\)", " ", plain))
    words = [SHORT_FORMS.get(word, word) for word in words]
    stem = [word for word in words if word not in LEGAL_FORMS | LIFE | TRADE]
    return NameParts(" ".join(stem), any(word in LIFE for word in words))


def typo_keys(stem: str) -> list[str]:
    """The name itself and the name without each of its letters. Two names one typing error apart
    always share a key, so a join on keys finds them without comparing everything with everything."""
    return sorted({stem, *(stem[:i] + stem[i + 1 :] for i in range(len(stem)))}) if stem else []


def likeness(one: str, other: str) -> float:
    """1 for the same proper name, 0.9 for one typing error in a name long enough, 0 otherwise."""
    if not one or not other:
        return 0.0
    if one == other:
        return 1.0
    if min(len(one), len(other)) >= SHORTEST_FUZZY and OSA.distance(one, other) == 1:
        return 0.9
    return 0.0


def domain_of(address: str | None) -> str | None:
    """``https://www.name.example/x`` and ``person@name.example`` both give ``name.example``."""
    if not address:
        return None
    host = address.strip().lower().rpartition("@")[2]
    host = re.sub(r"^[a-z]+://", "", host).partition("/")[0].removeprefix("www.")
    return host if "." in host else None


def same_feature(one: str | None, other: str | None) -> float:
    """How well two descriptions of a feature agree, from 0 to 1, whatever the order of the words."""
    if not one or not other:
        return 0.0
    return round(fuzz.token_sort_ratio(one.casefold(), other.casefold()) / 100, 3)
