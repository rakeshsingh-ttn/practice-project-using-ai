"""Comment domain service."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core.exceptions import TicketNotFoundError
from app.models.comment import Comment
from app.repositories.comment_repository import CommentRepository
from app.repositories.ticket_repository import TicketRepository
from app.schemas.comment import CommentCreate
from app.services.access_policy import Actor, can_view

logger = logging.getLogger(__name__)


class CommentService:
    """Comment use cases for one authenticated user (the actor)."""

    def __init__(
        self,
        comment_repository: CommentRepository,
        ticket_repository: TicketRepository,
        session: Session,
        actor: Actor,
    ) -> None:
        self._comments = comment_repository
        self._tickets = ticket_repository
        self._session = session
        self._actor = actor

    def add_comment(self, ticket_id: int, data: CommentCreate) -> Comment:
        """Add a comment as the actor to a visible ticket, in any status."""
        ticket = self._tickets.get_by_id(ticket_id)
        if ticket is None or not can_view(self._actor, ticket):
            raise TicketNotFoundError(ticket_id=ticket_id)
        try:
            comment = self._comments.create(
                ticket_id=ticket_id,
                message=data.message,
                created_by=self._actor.user_id,
            )
            self._session.commit()
            self._session.refresh(comment)
            logger.info(
                "comment_created comment_id=%s ticket_id=%s created_by=%s",
                comment.id,
                ticket_id,
                self._actor.user_id,
            )
            return comment
        except Exception:
            self._session.rollback()
            raise
