"""Changes to tickets: prepared, confirmed by the user, and only then carried out.

The language model can only ask for a change. This module checks the request, words
the question to the user, and carries it out after a "yes". Everything the user reads
about a change is built here from the real arguments and results, so the model
cannot report something that did not happen.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints, ValidationError

from app.assistant.knowledge import Embedder
from app.assistant.llm import ToolCall
from app.assistant.ticket_tools import TicketTools, TicketToolsError
from app.schemas.ticket import TicketCreate, TicketStatus
from app.utils.text import stems
from app.utils.validation import first_problem

logger = logging.getLogger(__name__)

GET_TICKET = "get_ticket_details"
SEARCH_TICKETS = "search_tickets"
CREATE_TICKET = "create_ticket"
ADD_COMMENT = "add_ticket_comment"
SET_STATUS = "update_ticket_status"

# Only these run without asking the user. A tool that is in neither list, for
# example one that is added to the server later, is not offered to the model.
READ_TOOLS = frozenset({GET_TICKET, SEARCH_TICKETS})
CHANGE_TOOLS = frozenset({CREATE_TICKET, ADD_COMMENT, SET_STATUS})

# Measured on pairs of tickets: the same problem in other words scored 0.73 or more,
# different problems on the same topic 0.50 or less.
SIMILAR_ENOUGH = 0.6
MAX_SIMILAR = 3

# "Login shows error 500" gives four facts, "an issue with login" only one.
ENOUGH_FACTS = 3
DETAILS_MISSING = "DETAILS_MISSING"
_NO_FACTS = stems("""
    create open new ticket issue problem help support user customer want since today
    """)

# Support agents see every ticket, but only their own can be a duplicate.
OWN_ACTIVE = {"active_only": True, "own_only": True}

# A change that is not older than this can be the one that was just sent.
JUST_NOW = timedelta(minutes=2)


class ActionStatus(StrEnum):
    """What became of a proposed change."""

    PENDING = "pending"  # waiting for the user
    RUNNING = "running"
    DONE = "done"
    CANCELLED = "cancelled"  # the user said no or went on to something else
    REFUSED = "refused"  # the application said no, nothing changed
    UNKNOWN = "unknown"  # no answer, so it may or may not have happened


@dataclass(frozen=True)
class SimilarTicket:
    """An existing ticket that seems to describe the same problem."""

    id: int
    title: str
    status: str

    def __str__(self) -> str:
        return f"#{self.id} “{self.title}” ({self.status})"


@dataclass(frozen=True)
class Action:
    """One change that waits for the user's confirmation."""

    tool: str
    arguments: dict[str, Any]
    ticket_title: str
    similar: tuple[SimilarTicket, ...] = ()
    must_choose: bool = False


@dataclass(frozen=True)
class ActionResult:
    """What happened after the user confirmed."""

    status: ActionStatus
    text: str
    ticket_id: int | None = None


class NotPossibleError(Exception):
    """The change cannot be offered. The model gets the reason and can explain it."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.result = {"error": code, "message": message, **details}


# --- Preparing ---------------------------------------------------------------


# The limit for comments. It also applies to the description of a new ticket, because
# the user may add it to an existing ticket instead.
_Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
]


class _Ticket(TicketCreate):
    description: _Text


class _Comment(BaseModel):
    ticket_id: int
    comment: _Text


class _StatusChange(BaseModel):
    ticket_id: int
    status: TicketStatus


def prepare(
    call: ToolCall,
    tickets: TicketTools,
    embed: Embedder,
    already_shown: Collection[int] = (),
    said: str | None = None,
) -> Action:
    """Check a change that the model asked for, before the user is asked.

    Raises NotPossibleError when it cannot work. The checks here only avoid useless
    questions: the server checks everything again when the change is carried out.

    said is what the user wrote in this conversation. A ticket needs enough facts from
    it. None accepts any ticket, because the user was just asked for more.
    """
    try:
        if call.name == CREATE_TICKET:
            return _prepare_ticket(call.arguments, tickets, embed, already_shown, said)
        if call.name == ADD_COMMENT:
            return _prepare_comment(call.arguments, tickets)
        return _prepare_status(call.arguments, tickets)
    except ValidationError as exc:
        raise NotPossibleError("INVALID_INPUT", first_problem(exc)) from exc


def _prepare_ticket(
    arguments: dict[str, Any],
    tickets: TicketTools,
    embed: Embedder,
    already_shown: Collection[int],
    said: str | None,
) -> Action:
    names = ("title", "description", "priority")
    data = _Ticket.model_validate(
        {name: arguments[name] for name in names if name in arguments}
    )
    if said is not None and not _is_described(data, said):
        raise NotPossibleError(
            DETAILS_MISSING,
            "The user has not described the problem yet. Do not guess and do not call "
            "a tool. Ask in one message what exactly happens and who is affected.",
        )
    similar = find_similar(data.title, data.description, tickets, embed)
    return Action(
        tool=CREATE_TICKET,
        arguments={
            "title": data.title,
            "description": data.description,
            "priority": data.priority.value,
        },
        ticket_title=data.title,
        similar=similar,
        # The user is asked to choose only once for each similar ticket.
        must_choose=any(ticket.id not in already_shown for ticket in similar),
    )


def _is_described(data: TicketCreate, said: str) -> bool:
    """Tell whether the ticket holds enough facts that came from the user.

    The model's own words do not count. It fills gaps with sentences such as "The user
    is experiencing an issue with login".
    """
    facts = stems(said) & stems(f"{data.title} {data.description}")
    return len(facts - _NO_FACTS) >= ENOUGH_FACTS


def _prepare_comment(arguments: dict[str, Any], tickets: TicketTools) -> Action:
    data = _Comment.model_validate(arguments)
    ticket = _read_ticket(data.ticket_id, tickets)
    return Action(ADD_COMMENT, data.model_dump(), ticket["title"])


def _prepare_status(arguments: dict[str, Any], tickets: TicketTools) -> Action:
    data = _StatusChange.model_validate(arguments)
    ticket = _read_ticket(data.ticket_id, tickets)
    allowed = ticket["allowed_next_statuses"]
    if data.status.value not in allowed:
        raise NotPossibleError(
            "NOT_ALLOWED",
            f"Ticket #{data.ticket_id} is {ticket['status']}. This user cannot move "
            f"it to {data.status.value} now.",
            ticket_id=data.ticket_id,
            title=ticket["title"],
            current_status=ticket["status"],
            allowed_next_statuses=allowed,
        )
    return Action(SET_STATUS, data.model_dump(mode="json"), ticket["title"])


def _read_ticket(ticket_id: int, tickets: TicketTools) -> dict[str, Any]:
    outcome = tickets.call(GET_TICKET, {"ticket_id": ticket_id})
    if not outcome.ok:
        raise NotPossibleError(outcome.error_code, outcome.error)
    return outcome.data


def find_similar(
    title: str, description: str, tickets: TicketTools, embed: Embedder
) -> tuple[SimilarTicket, ...]:
    """Find active tickets of this user that describe the same problem.

    Two searches collect candidates: by shared words, and the latest tickets, because
    "cannot sign in" and "login fails" share no word. Then meanings are compared.
    """
    candidates: dict[int, dict[str, Any]] = {}
    for query in (f"{title} {description}", ""):
        found = tickets.call(SEARCH_TICKETS, {"query": query} | OWN_ACTIVE)
        if not found.ok:
            raise NotPossibleError(found.error_code, found.error)
        candidates |= {ticket["id"]: ticket for ticket in found.data["tickets"]}
    if not candidates:
        return ()

    existing = list(candidates.values())
    try:
        new, *others = embed(
            [f"{title}. {description}"]
            + [f"{ticket['title']}. {ticket['excerpt']}" for ticket in existing]
        )
    except Exception:
        # Two tickets for one problem are better than none.
        logger.exception("similar_tickets_not_compared")
        return ()
    scored = [
        (sum(a * b for a, b in zip(new, other, strict=True)), ticket)
        for other, ticket in zip(others, existing, strict=True)
    ]
    scored.sort(key=lambda pair: -pair[0])
    return tuple(
        SimilarTicket(ticket["id"], ticket["title"], ticket["status"])
        for score, ticket in scored[:MAX_SIMILAR]
        if score >= SIMILAR_ENOUGH
    )


def as_comment(action: Action, ticket: SimilarTicket) -> Action:
    """Turn a new ticket into a comment on a similar one that already exists."""
    return Action(
        tool=ADD_COMMENT,
        arguments={
            "ticket_id": ticket.id,
            "comment": action.arguments["description"],
        },
        ticket_title=ticket.title,
    )


# --- Asking the user ---------------------------------------------------------


def question(action: Action) -> str:
    """Return the question that the user answers with yes or no."""
    if action.tool == CREATE_TICKET:
        if not action.must_choose:
            return "Shall I create this ticket?"
        tickets = ", ".join(str(ticket) for ticket in action.similar)
        if len(action.similar) == 1:
            return (
                f"You already have a similar ticket: {tickets}. "
                "Should I add this to it, or create a new ticket?"
            )
        return (
            f"You already have similar tickets: {tickets}. "
            "Should I add this to one of them, or create a new ticket?"
        )
    name = f"ticket #{action.arguments['ticket_id']} “{action.ticket_title}”"
    if action.tool == ADD_COMMENT:
        return f"Shall I add this comment to {name}?"
    status = action.arguments["status"]
    if status == TicketStatus.CANCELLED:
        return f"Shall I cancel {name}? This cannot be undone."
    if status == TicketStatus.CLOSED:
        return f"Shall I close {name}? This cannot be undone."
    return f"Shall I change {name} to {status}?"


def confirm_label(action: Action) -> str:
    """Return the text of the button that carries the change out."""
    if action.tool == CREATE_TICKET:
        return "Create new ticket" if action.similar else "Create ticket"
    if action.tool == ADD_COMMENT:
        return "Add comment"
    labels: dict[str, str] = {
        TicketStatus.CANCELLED: "Yes, cancel the ticket",
        TicketStatus.CLOSED: "Yes, close the ticket",
    }
    return labels.get(action.arguments["status"], "Change status")


def fields(action: Action) -> list[tuple[str, str]]:
    """Return exactly what will be sent, for the user to check."""
    if action.tool == CREATE_TICKET:
        return [
            ("Title", action.arguments["title"]),
            ("Priority", action.arguments["priority"]),
            ("Description", action.arguments["description"]),
        ]
    if action.tool == ADD_COMMENT:
        return [("Comment", action.arguments["comment"])]
    return []


Decision = Literal["confirm", "cancel"]

_YES = {"yes", "y", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "confirmed"}
_NO = {"no", "n", "nope", "nah", "stop", "dont", "not", "never", "nevermind", "cancel"}
_ALSO_YES = (["go", "ahead"], ["do", "it"], ["please", "do"])
_POLITE = set("""
    please thanks thank you it that this the a go ahead do and looks good correct
    right fine great ticket comment now just mind
    """.split())
_VERBS = {
    CREATE_TICKET: {"create", "open", "submit", "raise"},
    ADD_COMMENT: {"add", "post", "send"},
    SET_STATUS: {"change", "update", "set", "status"},
}
# These two cannot be undone, so "yes, close it" must not cancel a ticket.
_FINAL_VERBS: dict[str, set[str]] = {
    TicketStatus.CLOSED: {"close"},
    TicketStatus.CANCELLED: {"cancel"},
}


def read_decision(text: str, action: Action) -> Decision | None:
    """Tell whether a typed message is a plain yes or no to this action.

    Every word has to be known. "Yes, but make it high priority" is neither, so it
    goes to the model, which prepares a corrected proposal.
    """
    words = re.findall(r"\w+", text.lower().replace("'", "").replace("’", ""))
    verbs = _VERBS[action.tool] | _FINAL_VERBS.get(
        action.arguments.get("status", ""), set()
    )
    known = _POLITE | verbs
    # When the question is about cancelling a ticket, "cancel" is not a no.
    no = _NO - verbs
    says_yes = bool(_YES & set(words)) or words[:2] in _ALSO_YES
    says_no = bool(no & set(words))
    if says_yes and not says_no and set(words) <= _YES | known:
        return None if action.must_choose else "confirm"
    if says_no and not says_yes and set(words) <= no | known:
        return "cancel"
    return None


# --- Carrying it out ---------------------------------------------------------


def carry_out(action: Action, tickets: TicketTools) -> ActionResult:
    """Run a confirmed change through the ticket tools and report what happened."""
    try:
        outcome = tickets.call(action.tool, action.arguments)
    except TicketToolsError as exc:
        if not exc.may_have_run:
            return ActionResult(
                ActionStatus.PENDING,
                "I can't reach the ticket system right now, so nothing was changed. "
                "Please try again in a moment.",
            )
        return _check_what_happened(action, tickets)
    if outcome.ok:
        return _success(action, outcome.data)
    if outcome.error_code == "TOOL_ERROR":
        # The tool broke down while it was working. It may have saved the change.
        return _check_what_happened(action, tickets)
    return ActionResult(
        ActionStatus.REFUSED,
        f"The application did not allow this: {outcome.error}. Nothing was changed.",
    )


def _success(
    action: Action, data: dict[str, Any], prefix: str = "Done. "
) -> ActionResult:
    if action.tool == CREATE_TICKET:
        ticket_id = data["id"]
        text = (
            f"I created ticket #{ticket_id} “{data['title']}” with "
            f"{data['priority']} priority. Its status is {data['status']}."
        )
    elif action.tool == ADD_COMMENT:
        ticket_id = action.arguments["ticket_id"]
        text = f"I added your comment to ticket #{ticket_id} “{action.ticket_title}”."
    else:
        ticket_id = data["id"]
        text = f"Ticket #{ticket_id} “{data['title']}” is now {data['status']}."
    return ActionResult(ActionStatus.DONE, prefix + text, ticket_id)


def _check_what_happened(action: Action, tickets: TicketTools) -> ActionResult:
    """Look whether an unanswered change was made. It is never sent twice."""
    try:
        data = _find_effect(action, tickets)
    except TicketToolsError:
        logger.warning("action_outcome_unknown tool=%s", action.tool)
        return ActionResult(
            ActionStatus.UNKNOWN,
            "The ticket system did not answer, so I don't know whether this was "
            "done. Please look at your tickets before you try again.",
        )
    if data is None:
        return ActionResult(
            ActionStatus.UNKNOWN,
            "The ticket system did not confirm this. I checked, and the change is "
            "not there so far. Please check again in a minute before you repeat it.",
        )
    return _success(
        action, data, "The ticket system was slow, so I checked: it worked. "
    )


def _find_effect(action: Action, tickets: TicketTools) -> dict[str, Any] | None:
    """Return the ticket if it shows the change, or None."""
    wanted = action.arguments
    if action.tool == CREATE_TICKET:
        query = {"query": wanted["title"]} | OWN_ACTIVE
        for ticket in tickets.call(SEARCH_TICKETS, query).data.get("tickets", []):
            if ticket["title"] == wanted["title"] and _is_recent(ticket["created_at"]):
                return dict(ticket)
        return None

    ticket = tickets.call(GET_TICKET, {"ticket_id": wanted["ticket_id"]}).data
    if action.tool == SET_STATUS:
        return ticket if ticket.get("status") == wanted["status"] else None
    for comment in ticket.get("comments", []):
        if (
            comment["author"] == "you"
            and comment["message"] == wanted["comment"]
            and _is_recent(comment["created_at"])
        ):
            return ticket
    return None


def _is_recent(timestamp: str) -> bool:
    return datetime.now(UTC) - datetime.fromisoformat(timestamp) < JUST_NOW


# --- Storing -----------------------------------------------------------------


def similar_as_json(action: Action) -> list[dict[str, Any]]:
    """Return the similar tickets in a form that a JSON column accepts."""
    return [asdict(ticket) for ticket in action.similar]
