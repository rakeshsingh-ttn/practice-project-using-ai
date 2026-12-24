"""Understanding a typed yes or no, and what a new ticket needs."""

from __future__ import annotations

import pytest

from app.assistant.actions import (
    Action,
    SimilarTicket,
    _is_described,
    read_decision,
)
from app.schemas.ticket import Priority, TicketCreate

CREATE = Action("create_ticket", {"title": "t", "description": "d"}, "t")
COMMENT = Action("add_ticket_comment", {"ticket_id": 1, "comment": "c"}, "t")
CANCEL = Action("update_ticket_status", {"ticket_id": 1, "status": "Cancelled"}, "t")
CLOSE = Action("update_ticket_status", {"ticket_id": 1, "status": "Closed"}, "t")


@pytest.mark.parametrize(
    ("text", "action", "expected"),
    [
        ("yes", CREATE, "confirm"),
        ("Yes, please!", CREATE, "confirm"),
        ("ok go ahead", CREATE, "confirm"),
        ("Go ahead", CREATE, "confirm"),
        ("yes create the ticket", CREATE, "confirm"),
        ("yes, add it", COMMENT, "confirm"),
        ("yes, cancel it", CANCEL, "confirm"),
        ("no", CREATE, "cancel"),
        ("No thanks", CREATE, "cancel"),
        ("don't create it", CREATE, "cancel"),
        ("don’t do it", CREATE, "cancel"),
        ("cancel", CREATE, "cancel"),
        ("don't cancel it", CANCEL, "cancel"),
        # "Cancel" may mean the ticket or this question.
        ("cancel", CANCEL, None),
        ("cancel it", CANCEL, None),
        # Closing and cancelling cannot be undone, so they are never mixed up.
        ("yes, close it", CLOSE, "confirm"),
        ("ok cancel", CLOSE, None),
        ("okay, cancel that", CLOSE, None),
        ("cancel", CLOSE, "cancel"),
        ("yes, close it", CANCEL, None),
        # Not a plain answer, so the model has to look at it.
        ("yes but make it high priority", CREATE, None),
        ("yes and also close ticket 5", CREATE, None),
        ("yes or no?", CREATE, None),
        ("what happens if I say yes?", CREATE, None),
        ("is that ok with you", CREATE, None),
        ("create", CREATE, None),
        ("thanks", CREATE, None),
        ("👍", CREATE, None),
        ("", CREATE, None),
    ],
)
def test_only_a_plain_answer_counts(
    text: str, action: Action, expected: str | None
) -> None:
    assert read_decision(text, action) == expected


def test_yes_is_no_answer_to_a_choice() -> None:
    similar = (SimilarTicket(7, "Login fails", "Open"),)
    action = Action(
        CREATE.tool, CREATE.arguments, "t", similar=similar, must_choose=True
    )

    assert read_decision("yes", action) is None
    assert read_decision("no", action) == "cancel"


@pytest.mark.parametrize(
    ("said", "title", "description", "expected"),
    [
        # Written by Gemini on 2026-12-23. It fills gaps with its own words.
        (
            "Create a ticket for an issue with login.",
            "Login issue",
            "User is experiencing an issue with login.",
            False,
        ),
        ("Create a ticket for an issue with login.", "Issue with login", "", False),
        # A convincing story, but the user said none of it.
        (
            "Create a ticket for an issue with login.",
            "Login fails with an error message",
            "The user cannot access their account since a password change.",
            False,
        ),
        ("Open a ticket, my app crashes", "App crash", "The app crashes.", False),
        (
            "Our team gets error 500 at login. Please open a ticket.",
            "Error 500 at login",
            "The whole team gets error 500 when logging in.",
            True,
        ),
        (
            "My invoice PDF will not download, please open a ticket",
            "Invoice PDF download fails",
            "The user cannot download the invoice PDF.",
            True,
        ),
        # The facts may come from several messages.
        (
            "Create a ticket for login\nIt fails for everyone since this morning",
            "Login fails",
            "Login fails for everyone since this morning.",
            True,
        ),
    ],
)
def test_ticket_needs_facts_from_the_user(
    said: str, title: str, description: str, expected: bool
) -> None:
    ticket = TicketCreate(
        title=title, description=description or title, priority=Priority.MEDIUM
    )

    assert _is_described(ticket, said) is expected
