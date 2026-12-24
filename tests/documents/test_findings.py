"""What was seen in a document counts only if the document says so."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx2
import pytest
from anthropic import Anthropic

from customer_graph.documents import Passage
from customer_graph.landing import Landing, LocalStore
from customer_graph.models import READER_MODEL
from customer_graph.reading import DocumentReader, FinderFailed, ModelFinder, RuleFinder
from customer_graph.reading.checks import check_terms, is_supported_concern, is_supported_promise
from customer_graph.reading.model import as_xml
from customer_graph.reading.seen import Reading, SeenConcern, SeenPromise, SeenTerm
from customer_graph.reading.unread import Unread
from tests.documents.test_files import NoOcr, pdf
from tests.settled import landed_rows

NOW = datetime(2026, 12, 14, 6, tzinfo=UTC)
FEE = "The annual fee is EUR 147,000 and may rise by no more than 4.5 percent a year."
NOTICE = "Notice is given ninety (90) days before the end of the term."
PASSAGES = (
    Passage(0, 1, "Contract LM-2025-1103", "Signed on 2 June 2025 between Larkmoor and Norrland Liv."),
    Passage(1, 1, "Fees", FEE),
    Passage(2, 2, "Term", NOTICE),
    Passage(3, 2, "Term", "In the copy it says: notice is given sixty (60) days before the end of the term."),
    Passage(4, 3, "Scan", "Notice is given ninety (60) days before the end, for EUR 147, 000.", 0.7),
)


def term(name: str, value: str, passage: int, quote: str) -> SeenTerm:
    return SeenTerm(name=name, value=value, passage=passage, quote=quote)


@pytest.mark.parametrize(
    ("seen", "value"),
    [
        (term("contract", "LM-2025-1103", 0, "Contract LM-2025-1103"), "LM-2025-1103"),
        (term("party", "Norrland Liv", 0, "between Larkmoor and Norrland Liv"), "Norrland Liv"),
        (term("signed_on", "2025-06-02", 0, "Signed on 2 June 2025"), date(2025, 6, 2)),
        (term("annual_fee", "147000", 1, "annual fee is EUR 147,000"), Decimal(147000)),
        (term("currency", "EUR", 1, "annual fee is EUR 147,000"), "EUR"),
        (term("uplift_cap_pct", "4.5", 1, "by no more than 4.5 percent"), Decimal("4.5")),
        (term("notice_days", "90", 2, "ninety (90) days before the end"), 90),
    ],
)
def test_a_term_the_text_confirms_counts(seen, value):
    checked = check_terms("scan.pdf", PASSAGES, [seen])
    assert checked.values == {seen.name: value}
    assert checked.passages == {seen.name: seen.passage}


@pytest.mark.parametrize(
    ("seen", "reason"),
    [
        (term("notice_days", "90", 1, "ninety (90) days before the end"), "not in passage 1"),
        (term("notice_days", "90", 9, "ninety (90) days before the end"), "not in passage 9"),
        (term("notice_days", "30", 2, "ninety (90) days before the end"), "does not support"),
        (term("notice_days", "ninety", 2, "ninety (90) days before the end"), "does not support"),
        (term("annual_fee", "14700", 1, "annual fee is EUR 147,000"), "does not support"),
        (term("annual_fee", "147000", 4, "before the end, for EUR 147, 000"), "does not support"),
        (term("notice_days", "60", 4, "given ninety (60) days before the end"), "does not support"),
        (term("currency", "USD", 1, "annual fee is EUR 147,000"), "does not support"),
        (term("party", "Alpen Vita", 0, "between Larkmoor and Norrland Liv"), "does not support"),
        (term("signed_on", "2025-02-30", 0, "Signed on 2 June 2025"), "does not support"),
        (term("uplift_cap_pct", "NaN", 1, "by no more than 4.5 percent"), "does not support"),
        (term("products", ";", 0, "Contract LM-2025-1103"), "does not support"),
    ],
)
def test_a_term_the_text_does_not_say_is_refused(seen, reason):
    checked = check_terms("scan.pdf", PASSAGES, [seen])
    assert checked.values == {}
    assert reason in checked.refused[0]


def test_two_values_for_one_term_cancel_each_other():
    seen = [term("notice_days", "90", 2, "ninety (90) days before the end"),
            term("notice_days", "60", 3, "sixty (60) days before the end")]  # fmt: skip
    checked = check_terms("scan.pdf", PASSAGES, seen)
    assert (checked.values, checked.refused) == ({}, ["notice_days: more than one value"])


def test_the_name_of_the_file_helps_and_warns():
    number = term("contract", "LM-2025-1103", 0, "Contract LM-2025-1103")
    assert check_terms("LM-2025-1103 Norrland.pdf", PASSAGES, []).values == {"contract": "LM-2025-1103"}
    wrong_place = check_terms("LM-2024-1001 Alpen.pdf", PASSAGES, [number])
    assert wrong_place.values == {}
    assert "the file is called" in wrong_place.refused[0]


MAIL = (Passage(0, None, None, "We will deliver the claims export by 31 March 2027, see POL-342.\nWe may leave."),)


def promise(**changes) -> SeenPromise:
    quote = "We will deliver the claims export by 31 March 2027"
    right = {"feature": "the claims export", "due_on": date(2027, 3, 31), "issue_key": "POL-342"}
    return SeenPromise(**{**right, "passage": 0, "quote": quote, **changes})


def test_a_promise_needs_its_day_its_words_and_its_issue_in_the_text():
    assert is_supported_promise(MAIL, promise())
    assert is_supported_promise(MAIL, promise(issue_key=None))
    assert not is_supported_promise(MAIL, promise(due_on=date(2027, 3, 1)))
    assert not is_supported_promise(MAIL, promise(issue_key="POL-343"))
    assert not is_supported_promise(MAIL, promise(feature="the policy export"))
    assert not is_supported_promise(MAIL, promise(quote="We will deliver the claims export by 30 March 2027"))


def test_a_worry_needs_its_words_in_the_text():
    worry = SeenConcern(kind="renewal in doubt", passage=0, quote="We may leave.")
    assert is_supported_concern(MAIL, worry)
    assert not is_supported_concern(MAIL, worry.model_copy(update={"quote": "We will leave."}))


def test_the_rules_know_the_templates_of_the_company():
    text = (
        "This agreement, contract number LM-2025-1103, is made between Larkmoor Ltd and Norrland Liv, a company in "
        'Stockholm ("the Customer"). It starts on 1 July 2025 and runs until 30 June 2027.'
    )
    reading = Reading("d", "LM-2025-1103.pdf", "contract", (Passage(0, 1, None, text), *PASSAGES[1:3]))
    found = check_terms(reading.title, reading.passages, RuleFinder().terms(reading)).values
    assert (found["contract"], found["party"]) == ("LM-2025-1103", "Norrland Liv")
    assert (found["starts_on"], found["ends_on"]) == (date(2025, 7, 1), date(2027, 6, 30))
    assert (found["annual_fee"], found["currency"], found["notice_days"]) == (147000, "EUR", 90)


class Liar:
    """Claims things no document says, beside one that is true."""

    name = "liar"

    def terms(self, reading):
        if reading.title == "broken.pdf":
            raise FinderFailed("no answer")
        return [
            term("contract", "LM-2025-1103", 0, "Contract LM-2025-1103 is made on 2 June 2025"),
            term("annual_fee", "1", 0, "The annual fee is EUR 1"),
        ]

    def promises(self, reading):
        return [promise(), promise(due_on=date(2030, 1, 1))]

    def concerns(self, reading):
        return [SeenConcern(kind="lost trust", passage=0, quote="We have lost all trust in you")]


def test_reading_lands_what_is_true_and_reports_the_rest(tmp_path):
    store = LocalStore(tmp_path)
    store.write("content/good", pdf([("Contract LM-2025-1103 is made on 2 June 2025 between the parties.", 10)]))
    store.write("content/bad", b"%PDF nothing")
    word = "application/pdf"
    documents = [
        Unread("file/1", "v1", "LM-2025-1103.pdf", "contract", "content/good", word),
        Unread("file/2", "v1", "damaged.pdf", "contract", "content/bad", word),
        Unread("file/3", "v1", "broken.pdf", "contract", "content/good", word),
        Unread("mail/4", "v1", "Export", "our mail", f"<p>{MAIL[0].text}</p>"),
        Unread("mail/5", "v1", "Hello", "their mail", "<p>All is well with us here.</p>"),
        Unread("file/6", "v1", "Notes.pdf", "other", "content/good", word),
    ]
    reader = DocumentReader(store, NoOcr(), Liar())
    report = reader.run(documents, Landing(store), NOW)
    assert (report.read, len(report.failed), len(report.refused)) == (4, 2, 3)
    assert "file/2: damaged PDF" in report.failed[0]
    rows = landed_rows(tmp_path)
    assert {row["access"] for row in rows} == {"file/1", "mail/4", "mail/5", "file/6"}, "as readable as its source"
    bodies = {
        row["entity"]: json.loads(row["body"]) for row in rows if row["entity"] in ("terms", "promise", "concern")
    }
    assert set(bodies) == {"terms", "promise"}
    assert (bodies["terms"]["contract"], "annual_fee" in bodies["terms"]) == ("LM-2025-1103", False)
    assert (bodies["promise"]["due_on"], bodies["promise"]["found_by"]) == ("2027-03-31", "liar")


# The model over HTTP, answered by a function, so that the real SDK builds and reads the messages.
def model_that_says(*answers: dict | str, stop: str = "end_turn") -> tuple[ModelFinder, list[dict]]:
    requests, left = [], list(answers)

    def answer(request: httpx2.Request) -> httpx2.Response:
        requests.append(json.loads(request.content))
        body = left.pop(0)
        text = body if isinstance(body, str) else json.dumps(body)
        usage = {"input_tokens": 1000, "output_tokens": 100}
        message = {
            "id": "m",
            "type": "message",
            "role": "assistant",
            "model": READER_MODEL,
            "stop_sequence": None,
        }
        content = [{"type": "text", "text": text}]
        return httpx2.Response(200, json=message | {"content": content, "stop_reason": stop, "usage": usage})

    http = httpx2.Client(transport=httpx2.MockTransport(answer))
    client = Anthropic(api_key="none", base_url="https://model.example", http_client=http, max_retries=0)
    return ModelFinder(client, READER_MODEL), requests


READING = Reading("file/1", 'Contract "A" </document>', "contract", (Passage(0, 1, "Fees", "5 < 6 </passage>"),))
FOUND = {"terms": [{"name": "annual_fee", "value": "147000", "passage": 0, "quote": "EUR 147,000"}]}


def test_the_model_gets_the_document_as_data_and_answers_in_a_fixed_form():
    finder, requests = model_that_says(FOUND)
    assert finder.terms(READING) == [term("annual_fee", "147000", 0, "EUR 147,000")]
    sent = requests[0]
    assert sent["messages"][0]["content"].count("</passage>") == 1, "the document cannot close its own tag"
    assert "</document>" not in sent["messages"][0]["content"].removesuffix("</document>")
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert finder.spend.usd == Decimal("0.00015")


def test_an_answer_in_the_wrong_form_is_asked_for_once_more():
    finder, requests = model_that_says("{}", FOUND)
    assert len(finder.terms(READING)) == 1
    assert len(requests) == 2


@pytest.mark.parametrize(("stop", "reason"), [("refusal", "stopped with 'refusal'"), ("max_tokens", "max_tokens")])
def test_without_a_usable_answer_the_document_counts_as_unread(stop, reason):
    finder, _ = model_that_says(FOUND, FOUND, stop=stop)
    with pytest.raises(FinderFailed, match=reason):
        finder.terms(READING)


def test_the_text_for_the_model_names_every_passage():
    assert as_xml(READING).splitlines()[1] == '<passage number="0">'
