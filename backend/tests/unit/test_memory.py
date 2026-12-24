"""How earlier conversations are described to the language model."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.assistant.memory import _choose, _day, _recap
from app.models.conversation import Conversation, Message

INDIA = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 3, 10, 1, 0, tzinfo=INDIA)


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        # One hour ago, but on the previous day where the user is.
        (datetime(2026, 3, 9, 18, 0, tzinfo=UTC), "Yesterday (2026-03-09)"),
        # The database returns UTC without a time zone.
        (datetime(2026, 3, 9, 19, 0), "Today (2026-03-10)"),
        (datetime(2026, 3, 1, 12, 0, tzinfo=UTC), "9 days ago (2026-03-01)"),
    ],
)
def test_day_is_named_like_the_user_would(moment: datetime, expected: str) -> None:
    assert _day(moment, NOW) == expected


def test_recap_contains_topic_tickets_and_last_answer() -> None:
    conversation = Conversation(updated_at=NOW - timedelta(days=1), summary="")
    messages = [
        Message(role="user", text="My refund\nis missing", details={}),
        Message(role="assistant", text="Noted.", details={"tickets": {"7": "Refund"}}),
    ]

    assert _recap(conversation, messages, NOW) == (
        "Yesterday (2026-03-09): the user wrote “My refund is missing”. "
        "Tickets: #7 “Refund”. The last answer was: “Noted.”"
    )


def test_conversation_without_a_question_is_left_out() -> None:
    assert _recap(Conversation(updated_at=NOW, summary=""), [], NOW) is None


def test_latest_conversations_and_fitting_older_ones_are_chosen() -> None:
    recaps = [f"Any update about topic {number}?" for number in range(10)]
    recaps[7] = "Two refunds are missing"

    # "Update" is in all of the others, so "refund" counts more.
    chosen = _choose(recaps, "Is there an update about my refund?")
    assert chosen[:3] == recaps[:3]
    assert recaps[7] in chosen
    assert len(chosen) == 6

    assert _choose(recaps, "Hello") == recaps[:3]
    assert _choose([], "Hello") == []
