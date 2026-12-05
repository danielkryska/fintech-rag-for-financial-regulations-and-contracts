"""Name normalisation and stem keys for the tenant-scoped entity index."""

from __future__ import annotations

import unicodedata

# NFKD leaves these non-combining letters untouched, so map them explicitly.
_TRANSLITERATIONS = str.maketrans(
    {
        "ł": "l",
        "Ł": "l",
        "ß": "ss",
        "ø": "o",
        "Ø": "o",
        "æ": "ae",
        "Æ": "ae",
        "đ": "d",
        "Đ": "d",
    }
)

# Longest first: one stripping pass removes the most specific ending.
_INFLECTION_ENDINGS: tuple[str, ...] = tuple(
    sorted(
        {
            # Polish
            "skiego",
            "ckiego",
            "skiemu",
            "ckiemu",
            "skiej",
            "ckiej",
            "skich",
            "ckich",
            "owie",
            "owej",
            "owym",
            "owy",
            "owa",
            "owe",
            "owi",
            "ski",
            "cki",
            "dzki",
            "ach",
            "ami",
            "ow",
            "om",
            "em",
            "ie",
            # German
            "ungen",
            "keiten",
            "heiten",
            "ung",
            "keit",
            "heit",
            "lich",
            "isch",
            "erin",
            "innen",
            "en",
            "er",
            "es",
            # French
            "eaux",
            "aux",
            "oux",
            "eres",
            # Italian
            "mente",
            "zioni",
            "zione",
            "elli",
            "etti",
            "ini",
            # Shared one-letter endings
            "y",
            "i",
            "a",
            "u",
            "e",
            "s",
            "o",
        },
        key=lambda ending: (-len(ending), ending),
    )
)

MIN_STEM_LENGTH = 3


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.translate(_TRANSLITERATIONS))
    without_marks = "".join(char for char in decomposed if not unicodedata.combining(char))
    return without_marks.casefold()


def stem_token(token: str) -> str:
    stem = normalize(token)
    # Iterate to a fixed point: every pass shortens the token, so a second call
    # on the result is always a no-op.
    while True:
        for ending in _INFLECTION_ENDINGS:
            if stem.endswith(ending) and len(stem) - len(ending) >= MIN_STEM_LENGTH:
                stem = stem[: -len(ending)]
                break
        else:
            return stem


def name_stems(text: str) -> tuple[str, ...]:
    tokens: list[str] = []
    current: list[str] = []
    for char in normalize(text) + " ":
        if char.isalnum():
            current.append(char)
        elif current:
            token = "".join(current)
            current = []
            if len(token) > 1 and not token.isdigit():
                tokens.append(token)
    stems = [stem_token(token) for token in tokens]
    unique: list[str] = []
    for stem in stems:
        if stem and stem not in unique:
            unique.append(stem)
    return tuple(unique)
