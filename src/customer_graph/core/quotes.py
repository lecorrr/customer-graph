"""Whether a quote really is in a text. Nothing a model extracts or claims counts without this."""

import re
import unicodedata

from rapidfuzz import fuzz

from customer_graph.core.facts_in_text import dates_in, numbers_in

SHORTEST = 12
# Text read by OCR has a wrong letter here and there. Numbers and dates get no such allowance.
OCR_LIKENESS = 92.0
_SAME = str.maketrans(
    {"“": '"', "”": '"', "„": '"', "’": "'", "‘": "'", "–": "-", "—": "-", "\u00a0": " ", "\u00ad": ""}
)


def normalised(text: str) -> str:
    """The text without the differences that come from typography and line breaks."""
    plain = unicodedata.normalize("NFKC", text).translate(_SAME)
    plain = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", plain)
    return " ".join(plain.casefold().split())


def contains_quote(text: str, quote: str, by_ocr: bool = False, shortest: int = SHORTEST) -> bool:
    wanted, given = normalised(quote).strip(" .\"'…"), normalised(text)
    if len(wanted) < shortest:
        return False
    if wanted in given:
        return True
    if not by_ocr:
        return False
    place = fuzz.partial_ratio_alignment(wanted, given, score_cutoff=OCR_LIKENESS)
    if place is None:
        return False
    found = given[place.dest_start : place.dest_end]
    return numbers_in(wanted) <= numbers_in(found) and dates_in(wanted) <= dates_in(found)
