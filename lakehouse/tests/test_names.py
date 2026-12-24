import pytest
from hypothesis import given
from hypothesis import strategies as st

from customer_lakehouse.gold.build import TABLES, in_order
from customer_lakehouse.names import domain_of, likeness, parts_of, same_feature, typo_keys
from customer_lakehouse.readers import meet_readers, people_of

STEMS = st.text(st.sampled_from("abcdefgh"), min_size=6, max_size=12)


@pytest.mark.parametrize(
    "written", ["Fjellheim Liv AS", "FJELLHEIM LIVSFORSIKRING", "Fjellheim Liv (Norway)", "fjellheim  liv, asa"]
)
def test_one_company_is_known_by_every_way_to_write_it(written):
    assert parts_of(written) == parts_of("Fjellheim Liv")


def test_life_and_other_insurance_of_one_house_are_two_customers():
    assert parts_of("Alpen Vita Leben").stem == parts_of("Alpen Vita Versicherung").stem
    assert parts_of("Alpen Vita Leben") != parts_of("Alpen Vita Versicherung")


def test_letters_with_marks_are_plain_letters():
    assert parts_of("Größe Ålesund Försäkring").stem == parts_of("Grosse Alesund Forsakring").stem


@given(STEMS, st.data())
def test_one_typing_error_is_found_through_a_shared_key(stem, data):
    place = data.draw(st.integers(0, len(stem) - 1))
    letter = data.draw(st.sampled_from("abcdefgh"))
    kind = data.draw(st.sampled_from(["dropped", "added", "changed", "swapped"]))
    typed = {
        "dropped": stem[:place] + stem[place + 1 :],
        "added": stem[:place] + letter + stem[place:],
        "changed": stem[:place] + letter + stem[place + 1 :],
        "swapped": stem[:place] + stem[place : place + 2][::-1] + stem[place + 2 :],
    }[kind]
    assert set(typo_keys(stem)) & set(typo_keys(typed))
    if min(len(stem), len(typed)) >= 6:
        assert likeness(stem, typed) in (0.9, 1.0)


@pytest.mark.parametrize(("one", "other"), [("vita", "vito"), ("alpina", "elpino"), ("", "alpina"), ("", "")])
def test_names_that_are_short_or_further_apart_are_not_alike(one, other):
    assert likeness(one, other) == 0


@pytest.mark.parametrize(
    ("address", "domain"),
    [
        ("https://www.fjellheim.example/om-oss", "fjellheim.example"),
        ("Ada@Fjellheim.example", "fjellheim.example"),
        ("fjellheim.example", "fjellheim.example"),
        ("fjellheim", None),
        ("", None),
        (None, None),
    ],
)
def test_the_domain_is_taken_from_web_and_mail_addresses(address, domain):
    assert domain_of(address) == domain


def test_the_same_feature_in_another_order_is_the_same():
    assert same_feature("claims export by e-mail", "export claims by E-Mail") == 1
    assert same_feature("claims export", None) == 0


PEOPLE = st.sampled_from("abcdef")
GROUPS = st.dictionaries(st.sampled_from(["g1", "g2", "g3"]), st.frozensets(PEOPLE), min_size=3)
LISTS = st.lists(st.lists(st.one_of(PEOPLE, st.sampled_from(["g1", "g2", "g3"])), max_size=4), min_size=1, max_size=4)


@given(LISTS, GROUPS)
def test_a_fact_from_several_records_is_for_those_who_may_read_them_all(lists, members):
    met = meet_readers(lists, members)
    allowed = frozenset.intersection(*(people_of(readers, members) for readers in lists))
    assert people_of(met, members) == allowed


@pytest.mark.parametrize("lists", [None, [], [None], [["a"], None], [["a"], []]])
def test_without_a_known_reader_nobody_may_read(lists):
    assert meet_readers(lists, {}) == []


def test_gold_tables_are_built_after_the_tables_they_read():
    groups = in_order({"b": "SELECT * FROM gold_a", "a": "SELECT 1", "c": "SELECT * FROM gold_a JOIN gold_b"})
    assert groups == [["a"], ["b"], ["c"]]
    assert sum(len(group) for group in in_order(TABLES)) == len(TABLES)
    with pytest.raises(ValueError, match="need each other: a, b"):
        in_order({"a": "FROM gold_b", "b": "FROM gold_a"})
