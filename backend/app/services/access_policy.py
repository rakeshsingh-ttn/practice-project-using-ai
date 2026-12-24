"""Who may do what with tickets.

This is the only place where access rules live. Services call it on every
operation, so the REST API and the MCP server enforce exactly the same rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.core.exceptions import ForbiddenError
from app.models.ticket import Ticket
from app.models.user import User
from app.schemas.ticket import TicketFilters, TicketStatus


class Role(StrEnum):
    """Application roles."""

    REQUESTER = "requester"
    AGENT = "agent"
    ADMIN = "admin"


STAFF_ROLES = frozenset({Role.AGENT, Role.ADMIN})

# A requester may withdraw a request or confirm that it was resolved.
REQUESTER_TARGET_STATUSES = frozenset(
    {TicketStatus.CANCELLED.value, TicketStatus.CLOSED.value}
)

# After creation, triage fields are decided by support staff.
STAFF_ONLY_FIELDS = ("priority", "assigned_to")


@dataclass(frozen=True)
class Actor:
    """The authenticated user on whose behalf an operation runs."""

    user_id: int
    role: str

    @classmethod
    def from_user(cls, user: User) -> Actor:
        """Build an actor from a user loaded from the database."""
        return cls(user_id=user.id, role=user.role)

    @property
    def is_staff(self) -> bool:
        """Unknown roles are not staff, so they get the least access."""
        return self.role in STAFF_ROLES


def can_view(actor: Actor, ticket: Ticket) -> bool:
    """Staff see every ticket; requesters see only the ones they created."""
    return actor.is_staff or ticket.created_by == actor.user_id


def scope_filters(actor: Actor, filters: TicketFilters | None) -> TicketFilters:
    """Limit a search to visible tickets, whatever the caller asked for."""
    scoped = filters or TicketFilters()
    if actor.is_staff:
        return scoped
    return scoped.model_copy(update={"created_by": actor.user_id})


def require_can_assign(actor: Actor, assigned_to: int | None) -> None:
    """Only staff may choose an assignee when creating a ticket."""
    if assigned_to is not None and not actor.is_staff:
        raise ForbiddenError(
            "Only support staff can assign tickets",
            field="assigned_to",
        )


def require_can_edit(actor: Actor, fields: set[str]) -> None:
    """Requesters may correct their own text but not change triage fields."""
    if actor.is_staff:
        return
    for field in STAFF_ONLY_FIELDS:
        if field in fields:
            raise ForbiddenError(
                f"Only support staff can change {field}",
                field=field,
            )


def can_set_status(actor: Actor, target: str) -> bool:
    """Requesters may only cancel or close; staff do the rest."""
    return actor.is_staff or target in REQUESTER_TARGET_STATUSES


def require_can_set_status(actor: Actor, target: str) -> None:
    """Raise ForbiddenError when the actor's role does not allow this status."""
    if can_set_status(actor, target):
        return
    raise ForbiddenError(
        f"Only support staff can move a ticket to {target}",
        field="status",
    )
