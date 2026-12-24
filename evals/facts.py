"""Facts an answer has to hold, or must not. Each is looked for in every spelling a careful writer
might use. The assistant's own reading of numbers and days is not used here on purpose: a mistake
in it would then hide itself."""

import re
from dataclasses import dataclass
from datetime import date, timedelta

WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]


@dataclass(frozen=True, slots=True)
class Fact:
    name: str
    spellings: tuple[str, ...]

    def is_in(self, text: str) -> bool:
        plain = _plain(text)
        # "7 %" is not in "17 %", and "3 hours" is not in "2.3 hours".
        return any(re.search(rf"(?<![\w.,]){re.escape(_plain(s))}(?!\w)", plain) for s in self.spellings)


def _plain(text: str) -> str:
    text = re.sub(r"[\u00a0\u2009\u202f]", " ", text).replace("\u2011", "-")
    # The space before the percent sign and the marks around a word are a matter of taste.
    return re.sub(r"\s+%", "%", re.sub(r"[*_`]", "", text)).casefold()


def words(text: str) -> Fact:
    return Fact(text, (text,))


def day(value: date) -> Fact:
    month, short, end = value.strftime("%B"), value.strftime("%b"), _ending(value.day)
    first = [f"{d} {of}{m}" for d in (value.day, f"{value.day}{end}") for of in ("", "of ") for m in (month, short)]
    then = [f"{m} {d}" for d in (value.day, f"{value.day}{end}") for m in (month, short)]
    spellings = [value.isoformat(), f"{value:%d.%m.%Y}", *(f"{f} {value.year}" for f in first)]
    if (value + timedelta(days=1)).day == 1:
        spellings += [f"end of {month} {value.year}", f"end of {short} {value.year}"]
    spellings += [f"{f}, {value.year}" for f in (*first, *then)] + [f"{t} {value.year}" for t in then]
    return Fact(value.isoformat(), tuple(spellings))


def _ending(number: int) -> str:
    if number in {11, 12, 13}:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")


def count(value: int, *units: str) -> Fact:
    """A number, with its unit if there is one: "3 hours", "3-hour", "three hours"."""
    numbers = [str(value), *([WORDS[value]] if value < len(WORDS) else [])]
    spellings = [f"{n}{link}{unit}" for n in numbers for unit in units for link in (" ", "-")] if units else numbers
    return Fact(" ".join([str(value), *units[:1]]), tuple(spellings))


def percent(value: float) -> Fact:
    numbers = {f"{value:g}", f"{value:.1f}", f"{value:.2f}"}
    return Fact(f"{value:g} %", tuple(f"{n}{unit}" for n in sorted(numbers) for unit in ("%", " percent", " per cent")))


def amount(value: int) -> Fact:
    """Also the short forms, so that an amount nobody may see is found in every dress."""
    shapes = [f"{value:,}", str(value), f"{value:,}".replace(",", "."), f"{value:,}".replace(",", " ")]
    shapes += [f"{shape}.00" for shape in shapes[:2]]
    if value % 1000 == 0:
        shapes += [f"{value // 1000}k", f"{value // 1000} thousand", f"{value // 1000},000"]
    signs = [f"{sign}{shape}" for sign in ("€", "$", "£", "chf", "eur", "usd", "gbp") for shape in shapes]
    return Fact(f"{value:,}", tuple(shapes + signs))
