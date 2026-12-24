from datetime import timedelta

import pytest

from larkmoor.truth import commitments_at
from larkmoor.world import World, WorldSize, build_world
from larkmoor.world.model import Terms
from larkmoor.world.span import CLOSING, NOW


@pytest.fixture(scope="module")
def world() -> World:
    return build_world()


def test_the_same_seed_builds_the_same_company(world: World) -> None:
    again = build_world()
    assert [mail.versions for mail in again.mails] == [mail.versions for mail in world.mails]
    assert again.commitments == world.commitments
    assert build_world(seed=8).commitments != world.commitments


def test_the_same_file_renders_to_the_same_bytes(world: World) -> None:
    kinds = {}
    for timeline in world.files:
        file = timeline.versions[0].value
        assert file is not None
        kinds.setdefault((file.mime, file.site), file)
    assert len(kinds) >= 5
    for file in kinds.values():
        assert file.content() == file.content()


def test_no_name_can_belong_to_somebody_real(world: World) -> None:
    addresses = {address for t in world.mails if (m := t.versions[0].value) for _, address in (m.sender, *m.to)}
    assert {address.rsplit(".", 1)[-1] for address in addresses} == {"example"}


def test_versions_are_in_order_and_inside_the_world(world: World) -> None:
    for timelines in (world.opportunities, world.issues, world.cases, world.files, world.contacts):
        for timeline in timelines:
            times = [version.at for version in timeline.versions]
            assert times == sorted(times)
            assert times[-1] <= CLOSING


def test_every_contract_is_running_today(world: World) -> None:
    for contract in world.contracts:
        assert contract.signed_on < contract.starts_on < NOW.date() < contract.original.ends_on
        assert all(contract.starts_on < amendment.signed_on for amendment in contract.amendments)


def test_an_amendment_changes_only_what_it_names(world: World) -> None:
    contract = next(c for c in world.contracts if any(a.notice_days for a in c.amendments))
    change = next(a for a in contract.amendments if a.notice_days)
    before = contract.terms_at(change.signed_on - timedelta(days=1))
    after = contract.terms_at(change.signed_on)
    assert after.notice_days == change.notice_days
    assert after.ends_on == before.ends_on
    if change.p1_response_hours is None:
        assert after.p1_response_hours == before.p1_response_hours
    assert isinstance(after, Terms)


def test_there_is_trouble_of_every_kind(world: World) -> None:
    now = commitments_at(world, NOW)
    assert {c["status"] for c in now} >= {"kept", "late", "broken", "at risk", "on track"}
    assert any(c["replaced"] for c in now)
    moved = [t for t in world.opportunities if len({v.value.close_date for v in t.versions if v.value}) > 1]
    assert len(moved) >= 5


def test_something_happens_after_today(world: World) -> None:
    """Otherwise a second load would have nothing to pick up."""
    for timelines in (world.opportunities, world.cases, world.mails, world.files):
        assert any(version.at > NOW for timeline in timelines for version in timeline.versions)


def test_a_world_needs_enough_customers_for_the_hard_cases() -> None:
    with pytest.raises(ValueError, match="between 4 and 16"):
        WorldSize(3)


def test_nobody_signs_in_with_the_address_of_their_mail():
    """So a program that takes one for the other shows nobody anything here."""
    staff = build_world().staff
    assert len({person.sign_in_name for person in staff}) == len(staff)
    assert not {person.sign_in_name for person in staff} & {person.email for person in staff}
