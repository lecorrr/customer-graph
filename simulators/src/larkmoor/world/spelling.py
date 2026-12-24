"""How busy people type a customer's name."""

import random
import unicodedata

SHORTENED = {
    "Forsikring": "Forsikr.",
    "Försäkring": "Försäkr.",
    "Livsforsikring": "Liv",
    "Versicherung": "Vers.",
    "Sachversicherung": "Sachvers.",
    "Lebensversicherung": "Leben",
    "Insurance": "Ins.",
    "Assurance": "Assur.",
    "Mutual": "Mut.",
    "Company": "Co.",
}


def shorten(name: str) -> str:
    return " ".join(SHORTENED.get(word, word) for word in name.split())


def plain_letters(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def slip(rng: random.Random, name: str) -> str:
    """Two neighbouring letters of the first word change places."""
    first, *rest = name.split()
    at = rng.randrange(2, len(first) - 2)
    typed = first[:at] + first[at + 1] + first[at] + first[at + 2 :]
    return " ".join([typed, *rest])


def as_typed(rng: random.Random, name: str, legal_name: str) -> str:
    """One of the ways a person enters this customer into a form."""
    variants = (
        name,
        legal_name,
        shorten(legal_name),
        plain_letters(name).upper(),
        slip(rng, name),
        f"{shorten(name)} ({rng.choice(('new', 'prod', 'group'))})",
    )
    return rng.choices(variants, (6, 5, 3, 3, 2, 1))[0]
