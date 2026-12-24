"""What the MCP tools return."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from app.schemas.common import UtcDatetime


class TicketSummary(BaseModel):
    """What every view of a ticket contains."""

    id: int
    title: str
    status: str
    priority: str
    created_at: UtcDatetime
    updated_at: UtcDatetime


class TicketComment(BaseModel):
    """A comment. Authors are given as roles, because names are not needed."""

    author: Literal["you", "support", "customer"]
    message: str
    created_at: UtcDatetime


class TicketDetails(TicketSummary):
    """Everything about one ticket that the caller may see."""

    description: str
    assigned_to: str | None
    allowed_next_statuses: list[str]
    comments: list[TicketComment]


class TicketMatch(TicketSummary):
    """One ticket in a list."""

    excerpt: str


class TicketSearchResult(BaseModel):
    """Tickets that matched a search, best match first."""

    tickets: list[TicketMatch]


class CommentAdded(BaseModel):
    """Confirmation of a stored comment."""

    ticket_id: int
    comment_id: int
    message: str
