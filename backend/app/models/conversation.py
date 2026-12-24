"""ORM models for the assistant's memory.

This is the assistant's own data. It never holds a copy of the knowledge base, and
the current state of a ticket is always read from the tickets table instead.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Conversation(Base):
    """A chat between one user and the assistant."""

    __tablename__ = "conversations"
    __table_args__ = (Index("idx_conversations_user_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    # Older messages in short form, written by the language model.
    summary: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    # Id of the last message that the summary covers. Zero means none.
    summarized_until: Mapped[int] = mapped_column(
        nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AssistantAction(Base):
    """A change the assistant proposed, what the user decided, and what happened."""

    __tablename__ = "assistant_actions"
    __table_args__ = (
        Index("idx_assistant_actions_conversation_id", "conversation_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    tool: Mapped[str] = mapped_column(String(50), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    ticket_title: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=""
    )
    # Tickets that look like the one to be created.
    similar: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    # True when a plain "yes" is not an answer: use a similar ticket or a new one?
    must_choose: Mapped[bool] = mapped_column(nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # The ticket that was created or changed.
    ticket_id: Mapped[int | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Message(Base):
    """One message of a conversation."""

    __tablename__ = "messages"
    __table_args__ = (Index("idx_messages_conversation_id", "conversation_id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # For answers: sources, steps taken and tickets mentioned.
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # The proposed change that is shown below this message.
    action_id: Mapped[int | None] = mapped_column(
        ForeignKey("assistant_actions.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
