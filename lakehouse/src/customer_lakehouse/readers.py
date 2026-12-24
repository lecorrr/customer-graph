"""Who may read a fact that was worked out from several records.

Readers are groups and people. Only somebody who may read every source may read the result, and two
lists of groups cannot simply be intersected: "Legal" and "All Staff" have no entry in common,
though everybody in Legal is staff. So the lists are compared by the people in them. Plain Python,
so it can be tested alone."""

from collections.abc import Iterable, Mapping

Members = Mapping[str, frozenset[str]]


def people_of(readers: Iterable[str], members: Members) -> frozenset[str]:
    """Everybody a list of readers stands for. An id without members is a person."""
    return frozenset(person for reader in readers for person in members.get(reader, frozenset({reader})))


def meet_readers(lists: Iterable[Iterable[str] | None] | None, members: Members) -> list[str]:
    """The readers of all lists at once. The narrowest list is kept as it is where that is exact,
    so its groups go on working for people who join them later."""
    if lists is None:
        return []
    known = [sorted(set(readers or ())) for readers in lists]
    if not known:
        return []
    shared = frozenset.intersection(*(people_of(readers, members) for readers in known))
    for readers in sorted(known, key=len):
        if people_of(readers, members) == shared:
            return readers
    return sorted(shared)
