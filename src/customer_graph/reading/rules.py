"""A finder made of patterns. It needs no model, so the whole system runs without a key, and it is
the baseline a model has to beat.

It knows the wording of the invented company's own templates and little else. The evaluation
measures that: on letters worded freely it finds a fraction of what is there."""

import re
from collections.abc import Iterator

from customer_graph.core.facts_in_text import dates_in, ids_in
from customer_graph.reading.checks import text_of
from customer_graph.reading.seen import ConcernKind, Reading, SeenConcern, SeenPromise, SeenTerm, TermName

_DAY = r"(\d{1,2} [A-Z][a-z]+ \d{4})"
TERMS: tuple[tuple[TermName, str], ...] = (
    ("contract", r"\b[Cc]ontract (?:number )?([A-Z]{2,4}-\d{4}-\d{4})"),
    ("party", r"\bbetween .+? and (.{3,80}?), [^,()]{3,40} \(\W?the Customer"),
    ("party", r"\bbetween .+? and (.{3,80}?)\. It takes effect"),
    ("amendment", r"\bAmendment No\. (\d+)"),
    ("signed_on", rf"\bSigned on {_DAY}"),
    ("starts_on", rf"\bstarts on {_DAY}"),
    ("ends_on", rf"\bruns until {_DAY}"),
    ("notice_days", r"\((\d+)\) days before the end of the term"),
    ("renewal_months", r"\bfurther periods of [a-z -]+\((\d+)\) months"),
    ("uplift_cap_pct", r"\bby no more than (\d+(?:\.\d+)?) percent"),
    ("p1_response_hours", r"\bpriority 1 within [a-z -]+\((\d+)\) hours"),
    ("annual_fee", r"\bannual fee is [A-Z]{3} (\d[\d,]*)\b"),
    ("currency", r"\bannual fee is ([A-Z]{3}) \d"),
    ("products", r"\bsupport for them: ([^.]+)\."),
)
# "report subscriptions by e-mail by the end of May": the word before the date ends the feature.
_BY = r" (?:no later than|by|for) (?=the end of|\d|[A-Z][a-z]+ \d)"
PROMISES = tuple(
    re.compile(pattern)
    for pattern in (
        r"\bAs discussed, (.+?) will be part of release\b",
        rf"\b[Ww]e will deliver (.+?){_BY}",
        rf"\b[Yy]ou will (?:get|have) (?!it\b)(.+?){_BY}",
        r"\bWe commit to having (.+?) live\b",
        r"\bGood news: (.+?) is approved\b",
        rf"\bmore time, and (.+?) will now arrive{_BY}",
        r"\bThe new date for (.+?) is\b",
        rf"^Larkmoor delivers (.+?){_BY}",
        rf"^We promised (.+?){_BY}",
        rf"^(.+?): Larkmoor commits to delivery{_BY}",
    )
)
CONCERNS: tuple[tuple[ConcernKind, re.Pattern[str]], ...] = (
    ("other supplier", re.compile(r"\b(?:other suppliers?|another (?:vendor|supplier))\b", re.IGNORECASE)),
    ("renewal in doubt", re.compile(r"\bwhether we should renew\b", re.IGNORECASE)),
    ("lost trust", re.compile(r"\blost (?:confidence|trust)\b", re.IGNORECASE)),
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"])")


class RuleFinder:
    name = "rules 2"

    def terms(self, reading: Reading) -> list[SeenTerm]:
        seen = []
        for number, text in _texts(reading):
            for name, pattern in TERMS:
                for match in re.finditer(pattern, text):
                    quote = _sentence_around(text, match)
                    seen.append(SeenTerm(name=name, value=_plain(name, match[1]), passage=number, quote=quote))
        return seen

    def promises(self, reading: Reading) -> list[SeenPromise]:
        seen = []
        for passage in reading.passages:
            for paragraph in passage.text.split("\n"):
                match = next((m for pattern in PROMISES if (m := pattern.search(paragraph))), None)
                days = dates_in(paragraph)
                if match and len(days) == 1:
                    key = next((x for x in sorted(ids_in(paragraph)) if re.fullmatch(r"[A-Z]{2,10}-\d+", x)), None)
                    seen.append(
                        SeenPromise(
                            feature=match[1], due_on=days.pop(), issue_key=key, passage=passage.number, quote=paragraph
                        )
                    )
        return seen

    def concerns(self, reading: Reading) -> list[SeenConcern]:
        return [
            SeenConcern(kind=kind, passage=number, quote=_sentence_around(text, match))
            for number, text in _texts(reading)
            for kind, pattern in CONCERNS
            if (match := pattern.search(text))
        ]


def _texts(reading: Reading) -> Iterator[tuple[int, str]]:
    for passage in reading.passages:
        yield passage.number, " ".join(text_of(passage).split())


def _plain(name: TermName, words: str) -> str:
    if name in ("signed_on", "starts_on", "ends_on"):
        days = dates_in(words)
        return days.pop().isoformat() if days else words
    if name == "products":
        return ";".join(part.strip() for part in words.split(","))
    return words.replace(",", "") if name == "annual_fee" else words


def _sentence_around(text: str, match: re.Match[str]) -> str:
    start = max((m.end() for m in SENTENCE_END.finditer(text) if m.end() <= match.start()), default=0)
    end = min((m.start() for m in SENTENCE_END.finditer(text) if m.start() >= match.end()), default=len(text))
    return text[start:end]
