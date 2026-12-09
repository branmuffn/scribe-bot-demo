"""First names that skip titles (B8, Brian 2026-11-25: the talk bar said "Dr. 37%" for "Dr. ..."; titles in general).

first_name("Dr. Nina Okafor") -> "Nina";  first_name("Dr. Okafor") -> "Dr. Okafor" (a title and one word: keep both,
"Okafor" alone reads oddly);  first_name("Alex Rivera") -> "Alex". Used wherever a person's short name is shown or
matched (talk bar, People pages, duplicate suggestions, name patches in AI text), so past and future talks agree."""
from __future__ import annotations

TITLES = {"dr", "doctor", "mr", "mrs", "ms", "mx", "miss", "prof", "professor", "rev", "reverend", "pastor", "rabbi",
          "fr", "sir", "dame", "hon", "judge", "coach", "capt", "captain", "sgt", "lt", "col", "gen", "officer",
          "nurse", "sen", "rep", "gov"}   # P3-04: not "dean", a common first name


def is_title(word: str) -> bool:
    return word.rstrip(".").lower() in TITLES


def first_name(name: str | None) -> str:
    words = (name or "").split()
    if not words:
        return ""
    i = 0
    while i < len(words) - 1 and is_title(words[i]):
        i += 1
    if i == 0:
        return words[0]
    rest = words[i:]
    return rest[0] if len(rest) > 1 else " ".join(words[i - 1:])


PLAIN_TITLES = {"dr", "mr", "mrs", "ms", "mx", "prof"}   # never a first name


def short_names(name: str | None) -> set[str]:
    """Every one-word name a person can be called by, lower case: the first name above, and the plain first word when
    it could itself be a name (P3-04: "Coach Carter" is also "Coach", "Judge Reinhold" also "Judge")."""
    words = (name or "").split()
    out = {first_name(name).lower()} if words else set()
    if words and not words[0].endswith(".") and words[0].lower() not in PLAIN_TITLES:
        out.add(words[0].lower())
    return {w for w in out if w and " " not in w}
