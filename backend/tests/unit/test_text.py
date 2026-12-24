"""The words that the ticket search and the knowledge base look for."""

from __future__ import annotations

from app.utils.text import keywords


def test_keywords_leaves_out_what_is_in_almost_every_text() -> None:
    # Without this, the "s" of "student's" would find every ticket.
    assert keywords("A student's discount for Mr. O'Neill?") == [
        "student",
        "discount",
        "mr",
        "neill",
    ]
    assert keywords("It doesn't work and I can’t log in, we're lost") == [
        "work",
        "log",
        "lost",
    ]


def test_keywords_keeps_codes_numbers_and_words_of_other_languages() -> None:
    assert keywords("Error 500 in step 2, step 2!") == ["error", "500", "step", "2"]
    assert keywords("The screen says 'E5'") == ["screen", "says", "e5"]
    assert keywords("ÜBERWEISUNG fehlt") == ["überweisung", "fehlt"]
