"""Ticket domain service including status state machine."""

from __future__ import annotations

import builtins
import logging

from sqlalchemy.orm import Session

from app.core.exceptions import (
    BusinessValidationError,
    InvalidStatusTransitionError,
    TicketNotFoundError,
)
from app.models.ticket import Ticket
from app.repositories.ticket_repository import TicketRepository
from app.repositories.user_repository import UserRepository
from app.schemas.ticket import (
    Priority,
    TicketCreate,
    TicketFilters,
    TicketStats,
    TicketStatus,
    TicketUpdate,
)
from app.services.access_policy import (
    Actor,
    can_set_status,
    can_view,
    require_can_assign,
    require_can_edit,
    require_can_set_status,
    scope_filters,
)
from app.utils.text import keywords

logger = logging.getLogger(__name__)

# With several hundred words, the query would be too complex for the database.
MAX_SEARCH_WORDS = 50

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    TicketStatus.OPEN.value: {
        TicketStatus.IN_PROGRESS.value,
        TicketStatus.CANCELLED.value,
    },
    TicketStatus.IN_PROGRESS.value: {
        TicketStatus.RESOLVED.value,
        TicketStatus.CANCELLED.value,
    },
    TicketStatus.RESOLVED.value: {TicketStatus.CLOSED.value},
    TicketStatus.CLOSED.value: set(),
    TicketStatus.CANCELLED.value: set(),
}

# Tickets that somebody still has to work on.
ACTIVE_STATUSES = (TicketStatus.OPEN.value, TicketStatus.IN_PROGRESS.value)


class TicketService:
    """Ticket use cases for one authenticated user (the actor).

    Owns transactions and status transition rules. The actor is fixed when the
    service is built, so no method can be called without an access check.
    """

    def __init__(
        self,
        ticket_repository: TicketRepository,
        user_repository: UserRepository,
        session: Session,
        actor: Actor,
    ) -> None:
        self._tickets = ticket_repository
        self._users = user_repository
        self._session = session
        self._actor = actor

    def create(self, data: TicketCreate) -> Ticket:
        """Create an Open ticket owned by the actor and commit on success."""
        require_can_assign(self._actor, data.assigned_to)
        self._validate_assignee(data.assigned_to)
        try:
            ticket = self._tickets.create(
                {
                    "title": data.title,
                    "description": data.description,
                    "priority": data.priority.value,
                    "status": TicketStatus.OPEN.value,
                    "assigned_to": data.assigned_to,
                    "created_by": self._actor.user_id,
                }
            )
            self._session.commit()
            self._session.refresh(ticket)
            logger.info(
                "ticket_created ticket_id=%s created_by=%s",
                ticket.id,
                self._actor.user_id,
            )
            return ticket
        except Exception:
            self._session.rollback()
            raise

    def list(
        self,
        filters: TicketFilters | None = None,
        *,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[Ticket], int]:
        """List tickets the actor may see, with optional filters."""
        scoped = scope_filters(self._actor, filters)
        return self._tickets.list(scoped, skip=skip, limit=limit)

    def search(
        self,
        text: str,
        *,
        active_only: bool = False,
        own_only: bool = False,
        limit: int = 10,
    ) -> builtins.list[Ticket]:
        """Find visible tickets by any word of the text, best match first.

        list() needs the exact phrase, which suits a search box. This suits free
        text such as "problem with my refund". Empty text returns recent tickets.
        """
        # "refunds" should also find "refund".
        words = [
            word[:-1] if len(word) > 3 and word.endswith("s") else word
            for word in keywords(text)[:MAX_SEARCH_WORDS]
        ]
        visible = scope_filters(self._actor, None).created_by
        return self._tickets.search(
            words,
            created_by=self._actor.user_id if own_only else visible,
            statuses=ACTIVE_STATUSES if active_only else None,
            limit=limit,
        )

    def allowed_statuses(self, ticket: Ticket) -> builtins.list[str]:
        """Return the statuses the actor could move this ticket to right now."""
        return [
            status.value
            for status in TicketStatus
            if status.value in ALLOWED_TRANSITIONS.get(ticket.status, set())
            and can_set_status(self._actor, status.value)
        ]

    def get(self, ticket_id: int) -> Ticket:
        """Return a visible ticket with comments or raise TicketNotFoundError.

        A ticket the actor may not see gives the same error as a missing one, so
        guessing ids does not reveal which tickets exist.
        """
        ticket = self._tickets.get_by_id(ticket_id)
        if ticket is None or not can_view(self._actor, ticket):
            raise TicketNotFoundError(ticket_id=ticket_id)
        return ticket

    def list_for_export(
        self,
        filters: TicketFilters | None = None,
        *,
        skip: int = 0,
        limit: int = 50,
    ) -> builtins.list[Ticket]:
        """Return the actor's own tickets for CSV export."""
        return self._tickets.list_for_export(
            self._actor.user_id,
            filters,
            skip=skip,
            limit=limit,
        )

    def stats(self, filters: TicketFilters | None = None) -> TicketStats:
        """Return dashboard aggregations over the tickets the actor may see."""
        raw = self._tickets.aggregate_stats(scope_filters(self._actor, filters))
        return TicketStats.model_validate(raw)

    def update_fields(self, ticket_id: int, data: TicketUpdate) -> Ticket:
        """Update non-status fields and commit on success."""
        ticket = self.get(ticket_id)
        updates = data.model_dump(exclude_unset=True)
        require_can_edit(self._actor, set(updates))
        if "assigned_to" in updates:
            self._validate_assignee(updates["assigned_to"])
        if "priority" in updates and isinstance(updates["priority"], Priority):
            updates["priority"] = updates["priority"].value
        try:
            ticket = self._tickets.update(ticket, updates)
            self._session.commit()
            self._session.refresh(ticket)
            return ticket
        except Exception:
            self._session.rollback()
            raise

    def transition_status(
        self,
        ticket_id: int,
        new_status: TicketStatus | str,
    ) -> Ticket:
        """Apply an allowed status transition and commit on success."""
        ticket = self.get(ticket_id)
        target = (
            new_status.value if isinstance(new_status, TicketStatus) else new_status
        )
        require_can_set_status(self._actor, target)
        current = ticket.status
        allowed = ALLOWED_TRANSITIONS.get(current, set())
        if target not in allowed:
            logger.info(
                "invalid_status_transition ticket_id=%s from=%s to=%s",
                ticket_id,
                current,
                target,
            )
            raise InvalidStatusTransitionError(
                from_status=current,
                to_status=target,
            )
        try:
            ticket = self._tickets.update(ticket, {"status": target})
            self._session.commit()
            self._session.refresh(ticket)
            logger.info(
                "ticket_status_changed ticket_id=%s from=%s to=%s",
                ticket_id,
                current,
                target,
            )
            return ticket
        except Exception:
            self._session.rollback()
            raise

    def _validate_assignee(self, assigned_to: int | None) -> None:
        if assigned_to is None:
            return
        if self._users.get_by_id(assigned_to) is None:
            raise BusinessValidationError(
                detail=f"Assignee user id {assigned_to} does not exist",
                code="ASSIGNEE_NOT_FOUND",
                field="assigned_to",
            )
