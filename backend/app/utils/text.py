"""Text helpers shared by ticket search and the knowledge base."""

from __future__ import annotations

import re

# Words that say nothing about the topic of a text.
STOP_WORDS = frozenset("""
    a about am an and any are as at be been but by can could did do does for from get
    had has have how i if in into is it its me my need no not of on or our please
    should so some tell that the their them then there these they this to up us was
    we were what when where which who why will with would you your
    """.split())


# "can't", and the ends of "student's" and "we're"
_SHORT_FORM = re.compile(r"\b\w+n['’]t\b|\b['’]\w{1,2}\b")


def keywords(text: str) -> list[str]:
    """Return the distinct meaningful words of a text, in order."""
    # A single letter is in almost every text, a single digit can be a number.
    words = re.findall(r"\w\w+|\d", _SHORT_FORM.sub(" ", text.lower()))
    return list(dict.fromkeys(word for word in words if word not in STOP_WORDS))


def stems(text: str) -> set[str]:
    """Return the meaningful words, cut so that "refunds" and "refund" are the same."""
    return {word[:5] for word in keywords(text)}


def shorten(text: str, max_chars: int) -> str:
    """Return the text on one line, cut at a word when it is too long."""
    line = " ".join(text.split())
    if len(line) <= max_chars:
        return line
    cut = line[: max_chars - 1]
    return f"{cut.rsplit(' ', 1)[0]}…"
