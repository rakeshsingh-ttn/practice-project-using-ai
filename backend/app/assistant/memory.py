"""What the assistant remembers.

- This conversation: the latest messages word for word, older ones as a summary.
- Earlier conversations: a dated line with the tickets it was about, for the latest
  ones and for older ones that fit the new message.

Only what was said is remembered. The state of a ticket is always read again, and
company rules come from the knowledge base.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from app.assistant.actions import ActionStatus
from app.assistant.llm import (
    LanguageModel,
    LanguageModelError,
    Step,
    assistant_said,
    user_said,
)
from app.models.conversation import AssistantAction, Conversation, Message
from app.repositories.conversation_repository import ConversationRepository
from app.utils.text import shorten, stems

logger = logging.getLogger(__name__)

# When this many messages are waiting, the older half is put into the summary.
SUMMARIZE_AT = 20
KEEP_WORD_FOR_WORD = 10

LATEST_CONVERSATIONS = 3
FITTING_CONVERSATIONS = 3
SEARCHED_CONVERSATIONS = 50

USER = "user"
ASSISTANT = "assistant"

_NOTES = {
    ActionStatus.PENDING: "Not confirmed yet, so nothing was changed.",
    ActionStatus.CANCELLED: "The user did not confirm this. Nothing was changed.",
    ActionStatus.REFUSED: "The application did not allow it. Nothing was changed.",
    ActionStatus.DONE: "The user confirmed this and it was done.",
}
_UNCLEAR = "Confirmed, but it is not known whether it was done."


@dataclass(frozen=True)
class Memory:
    """What is known before the user's new message is answered."""

    recent: list[Step]
    summary: str
    earlier: list[str]


def recall(
    repository: ConversationRepository,
    conversation: Conversation,
    new_message: str,
    now: datetime,
) -> Memory:
    """Collect what to remember for the answer to a new message."""
    messages = repository.messages(
        conversation.id, after_id=conversation.summarized_until
    )
    actions = {action.id: action for action in repository.actions(conversation.id)}
    others = [
        other
        for other in repository.list(conversation.user_id, SEARCHED_CONVERSATIONS + 1)
        if other.id != conversation.id
    ]
    written = repository.messages_by_conversation([other.id for other in others])
    recaps = [_recap(other, written.get(other.id, []), now) for other in others]
    return Memory(
        # Bounded even if summarizing failed for a long time.
        recent=[_as_step(message, actions) for message in messages[-SUMMARIZE_AT:]],
        summary=conversation.summary,
        earlier=_choose([recap for recap in recaps if recap], new_message),
    )


def summarize_if_long(
    repository: ConversationRepository,
    conversation: Conversation,
    model: LanguageModel,
    instructions: str,
) -> tuple[str, int] | None:
    """Return a new summary and the last message it covers, or None if not needed."""
    waiting = repository.messages(
        conversation.id, after_id=conversation.summarized_until
    )
    if len(waiting) < SUMMARIZE_AT:
        return None
    older = waiting[:-KEEP_WORD_FOR_WORD]
    lines = [f"{message.role}: {message.text}" for message in older]
    if conversation.summary:
        lines.insert(0, f"Summary so far: {conversation.summary}")
    last_id = older[-1].id
    # Ends the read transaction before the slow request to the model.
    repository.release()
    try:
        reply = model.reply(instructions, [user_said("\n".join(lines))], [])
    except LanguageModelError as exc:
        # Not urgent: the messages are still there, so the next turn tries again.
        logger.warning("summary_failed reason=%s", exc)
        return None
    return reply.text, last_id


def _as_step(message: Message, actions: dict[int, AssistantAction]) -> Step:
    if message.role == USER:
        return user_said(message.text)
    action = actions.get(message.action_id or 0)
    if action is None:
        return assistant_said(message.text)
    # The model has to know what was proposed and what became of it.
    details = "\n".join(f"{name}: {value}" for name, value in action.arguments.items())
    note = _NOTES.get(ActionStatus(action.status), _UNCLEAR)
    return assistant_said(f"{message.text}\n{details}\n[{note}]")


def _recap(
    conversation: Conversation, messages: list[Message], now: datetime
) -> str | None:
    """Describe an earlier conversation in one line, without asking the model."""
    asked = [message.text for message in messages if message.role == USER]
    if not asked:
        return None
    parts = [f"{_day(conversation.updated_at, now)}: the user wrote"]
    parts.append(f"“{shorten(asked[0], 200)}”.")
    tickets: dict[str, str] = {}
    for message in messages:
        tickets |= message.details.get("tickets", {})
    if tickets:
        names = ", ".join(f"#{key} “{title}”" for key, title in tickets.items())
        parts.append(f"Tickets: {names}.")
    if conversation.summary:
        parts.append(f"Summary: {shorten(conversation.summary, 400)}")
    elif messages[-1].role == ASSISTANT:
        parts.append(f"The last answer was: “{shorten(messages[-1].text, 200)}”")
    return " ".join(parts)


def _choose(recaps: list[str], new_message: str) -> list[str]:
    """Pick the latest recaps, and older ones that share words with the message."""
    latest, older = recaps[:LATEST_CONVERSATIONS], recaps[LATEST_CONVERSATIONS:]
    wanted = stems(new_message)
    shared = [stems(recap) & wanted for recap in older]
    # A word that is in many conversations, like "update", says little about each.
    scores = [
        sum(1 / sum(word in other for other in shared) for word in words)
        for words in shared
    ]
    best = sorted(range(len(older)), key=lambda index: -scores[index])
    chosen = sorted(best[:FITTING_CONVERSATIONS])
    return latest + [older[index] for index in chosen if scores[index] > 0]


def _day(moment: datetime, now: datetime) -> str:
    """Name a day the way a user would, in the time zone of the server."""
    aware = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment
    day = aware.astimezone(now.tzinfo).date()
    days_ago = (now.date() - day).days
    name = {0: "Today", 1: "Yesterday"}.get(days_ago, f"{days_ago} days ago")
    return f"{name} ({day.isoformat()})"
