"""API schemas for the support assistant."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.schemas.common import RecordId, UtcDatetime


class MessageCreate(BaseModel):
    """A message to the assistant. Without a conversation id, a new one starts."""

    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
    ]
    conversation_id: RecordId | None = None


class DecisionCreate(BaseModel):
    """What the user decided about a proposed change."""

    decision: Literal["confirm", "cancel", "add_to_existing"]
    # The existing ticket to use, for add_to_existing.
    ticket_id: RecordId | None = None

    @model_validator(mode="after")
    def require_ticket_id(self) -> Self:
        """add_to_existing needs to know which ticket."""
        if self.decision == "add_to_existing" and self.ticket_id is None:
            raise ValueError("ticket_id is required for add_to_existing")
        return self


class SourceRead(BaseModel):
    """A passage that an answer refers to."""

    number: int
    document: str
    heading: str
    text: str


class TraceRead(BaseModel):
    """One thing the assistant did to find an answer."""

    kind: str
    text: str


class FieldRead(BaseModel):
    """One value of a proposed change."""

    label: str
    value: str


class SimilarTicketRead(BaseModel):
    """An existing ticket that seems to describe the same problem."""

    id: int
    title: str
    status: str


class ActionRead(BaseModel):
    """A proposed change and what became of it."""

    id: int
    tool: str
    status: str
    confirm_label: str
    fields: list[FieldRead]
    similar_tickets: list[SimilarTicketRead]


class MessageRead(BaseModel):
    """One message of a conversation."""

    id: int
    role: Literal["user", "assistant"]
    text: str
    created_at: UtcDatetime
    sources: list[SourceRead] = []
    trace: list[TraceRead] = []
    action: ActionRead | None = None


class ConversationRead(BaseModel):
    """A conversation in the list."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    updated_at: UtcDatetime


class ConversationDetail(ConversationRead):
    """A conversation with its messages."""

    messages: list[MessageRead]


class AnswerRead(BaseModel):
    """The assistant's answer and the conversation it belongs to."""

    conversation_id: int
    message: MessageRead


class ComponentStatus(BaseModel):
    """Whether one part of the assistant works."""

    ok: bool
    detail: str


class AssistantStatus(BaseModel):
    """The parts of the assistant, for troubleshooting."""

    model: ComponentStatus
    knowledge_base: ComponentStatus
    ticket_tools: ComponentStatus
