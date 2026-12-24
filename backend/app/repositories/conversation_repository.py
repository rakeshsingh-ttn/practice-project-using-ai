"""Data access for the assistant's conversations."""

from __future__ import annotations

import builtins
from collections.abc import Collection
from typing import Any

from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import Session

from app.models.conversation import AssistantAction, Conversation, Message


class ConversationRepository:
    """Queries for conversations, messages and actions (no commits).

    Everything is looked up together with the owner's id, so one user can never
    reach the conversation of another.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(self, user_id: int, title: str) -> Conversation:
        """Insert an empty conversation."""
        conversation = Conversation(user_id=user_id, title=title)
        self._session.add(conversation)
        self._session.flush()
        return conversation

    def get(self, conversation_id: int, user_id: int) -> Conversation | None:
        """Return a conversation if it belongs to the user."""
        return self._session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.user_id == user_id
            )
        )

    def list(self, user_id: int, limit: int) -> builtins.list[Conversation]:
        """Return the user's conversations, latest first."""
        statement = (
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit)
        )
        return builtins.list(self._session.scalars(statement).all())

    def messages(
        self, conversation_id: int, *, after_id: int = 0
    ) -> builtins.list[Message]:
        """Return messages in the order they were written."""
        statement = (
            select(Message)
            .where(Message.conversation_id == conversation_id, Message.id > after_id)
            .order_by(Message.id)
        )
        return builtins.list(self._session.scalars(statement).all())

    def messages_by_conversation(
        self, conversation_ids: builtins.list[int]
    ) -> dict[int, builtins.list[Message]]:
        """Return the messages of several conversations with one query."""
        statement = (
            select(Message)
            .where(Message.conversation_id.in_(conversation_ids))
            .order_by(Message.id)
        )
        found: dict[int, builtins.list[Message]] = {}
        for message in self._session.scalars(statement):
            found.setdefault(message.conversation_id, []).append(message)
        return found

    def add_message(
        self,
        conversation: Conversation,
        role: str,
        text: str,
        *,
        details: dict[str, Any] | None = None,
        action_id: int | None = None,
    ) -> Message:
        """Append a message and mark the conversation as recently used."""
        message = Message(
            conversation_id=conversation.id,
            role=role,
            text=text,
            details=details or {},
            action_id=action_id,
        )
        self._session.add(message)
        conversation.updated_at = func.now()
        self._session.flush()
        return message

    def release(self) -> None:
        """End the read transaction, so nothing is locked during a slow request."""
        self._session.rollback()

    def add_action(self, action: AssistantAction) -> AssistantAction:
        """Insert a proposed change."""
        self._session.add(action)
        self._session.flush()
        return action

    def actions(self, conversation_id: int) -> builtins.list[AssistantAction]:
        """Return all changes proposed in a conversation, oldest first."""
        statement = (
            select(AssistantAction)
            .where(AssistantAction.conversation_id == conversation_id)
            .order_by(AssistantAction.id)
        )
        return builtins.list(self._session.scalars(statement).all())

    def get_action(self, action_id: int, user_id: int) -> AssistantAction | None:
        """Return an action if it belongs to one of the user's conversations."""
        return self._session.scalar(
            select(AssistantAction)
            .join(Conversation, Conversation.id == AssistantAction.conversation_id)
            .where(AssistantAction.id == action_id, Conversation.user_id == user_id)
        )

    def has_action(self, user_id: int, statuses: Collection[str]) -> bool:
        """Tell whether any action of the user has one of these statuses."""
        statement = exists().where(
            AssistantAction.conversation_id == Conversation.id,
            AssistantAction.status.in_(statuses),
            Conversation.user_id == user_id,
        )
        return bool(self._session.scalar(select(statement)))

    def change_action_status(self, action_id: int, before: str, after: str) -> bool:
        """Move an action to the next status, unless someone else already did.

        The check and the change are one database statement. When a button is clicked
        twice, only one of the two requests gets True.
        """
        changed = self._session.execute(
            update(AssistantAction)
            .where(AssistantAction.id == action_id, AssistantAction.status == before)
            .values(status=after, decided_at=func.now())
            .returning(AssistantAction.id)
        )
        return changed.scalar() is not None
