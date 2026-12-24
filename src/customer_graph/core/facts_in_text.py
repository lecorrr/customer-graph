"""Numbers, dates and record ids in running text. What a model claims is compared with these, so a
value that cannot be read for certain is left out rather than guessed."""

import calendar
import re
from datetime import date
from decimal import Decimal

MONTHS = {name.casefold(): number for number, name in enumerate(calendar.month_name) if name}
MONTHS |= {name.casefold(): number for number, name in enumerate(calendar.month_abbr) if name}
MONTHS["sept"] = 9
_MONTH = "(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(\d{4})"
_LAST = r"\b(?:end|last day) of "
# Every form is unambiguous. "03/04/2027" is not here: it is two different days.
_DATE_FORMS = (
    (re.compile(rf"\b{_YEAR}-(\d{{2}})-(\d{{2}})"), lambda m: (m[1], m[2], m[3])),
    (re.compile(rf"\b{_DAY} {_MONTH},? {_YEAR}\b", re.I), lambda m: (m[3], m[2], m[1])),
    (re.compile(rf"\b{_MONTH} {_DAY},? {_YEAR}\b", re.I), lambda m: (m[3], m[1], m[2])),
    (re.compile(rf"\b(\d{{1,2}})\.(\d{{1,2}})\.{_YEAR}\b"), lambda m: (m[3], m[2], m[1])),
    (re.compile(rf"{_LAST}{_MONTH},? {_YEAR}\b", re.I), lambda m: (m[2], m[1], "31")),
)
_QUARTER_END = re.compile(rf"{_LAST}Q([1-4]) {_YEAR}\b", re.I)

_SMALL_WORDS = [
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
    "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
]  # fmt: skip
_TENS_WORDS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SMALL = dict(zip(_SMALL_WORDS, range(1, 20), strict=True))
_TENS = dict(zip(_TENS_WORDS, range(20, 100, 10), strict=True))
_WORD = "|".join([*_SMALL, *_TENS, "hundred"])
_WORDS = rf"\b(?:{_WORD})(?:[ -](?:and )?(?:{_WORD}))*\b"
_NUMBER_WORDS = re.compile(_WORDS, re.I)
_WORDS_AND_DIGITS = re.compile(rf"({_WORDS}) \((\d+)\)", re.I)
_DIGITS_IN_BRACKETS = re.compile(r"\(\d+\)")
# "147, 000" and "147 000" are left out: whoever takes them for 147 is wrong by a factor of a thousand.
_DIGITS = re.compile(
    r"(?<![\w.,])(?<!\d\s)(?<!\d[.,]\s)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w.,]*\d)(?![.,]?\s\d{3}\b)", re.ASCII
)
_IDS = re.compile(r"\b(?:[A-Z]{2,10}-\d+(?:-\d+)*|[A-Z]{2,4}\d{5,})\b")


def dates_in(text: str) -> set[date]:
    return set(_dates(text)[0])


def _dates(text: str) -> tuple[list[date], str]:
    """The dates, and the text without them, so that their digits do not count as numbers too."""
    found = []
    for quarter, year in _QUARTER_END.findall(text):
        found.append(_last_day(int(year), 3 * int(quarter)))
    text = _QUARTER_END.sub(" ", text)
    for pattern, parts in _DATE_FORMS:
        for match in pattern.finditer(text):
            year, month, day = parts(match)
            number = MONTHS.get(month.casefold()) or int(month)
            is_last = pattern.pattern.startswith(_LAST)
            try:
                found.append(_last_day(int(year), number) if is_last else date(int(year), number, int(day)))
            except ValueError:
                continue
        text = pattern.sub(" ", text)
    return found, text


def _last_day(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def numbers_in(text: str) -> set[Decimal]:
    """Numbers in digits ("48,500", "2.5") or in words ("forty-five"). Dates and ids do not count."""
    rest = _IDS.sub(" ", _dates(text)[1])
    found = {Decimal(whole.replace(",", "") + fraction) for whole, fraction in _DIGITS.findall(rest)}
    return found | {_spelled(match[0]) for match in _NUMBER_WORDS.finditer(rest)}


def is_spelled_alike(text: str) -> bool:
    """Contracts write "ninety (90)". Whether every number in brackets agrees with the words before it."""
    pairs = _WORDS_AND_DIGITS.findall(text)
    if len(pairs) != len(_DIGITS_IN_BRACKETS.findall(text)):
        return False
    return all(_spelled(words) == Decimal(digits) for words, digits in pairs)


def _spelled(words: str) -> Decimal:
    total = 0
    for word in re.split(r"[ -]", words.casefold()):
        if word == "hundred":
            total = max(total, 1) * 100
        else:
            total += _SMALL.get(word) or _TENS.get(word) or 0
    return Decimal(total)


def ids_in(text: str) -> set[str]:
    """Keys of records, such as POL-1042, CS0020058 or LMK-2024-0012."""
    return set(_IDS.findall(text))
