"""Support assistant endpoints."""

from fastapi import APIRouter

from app.api.deps import AssistantSvc
from app.schemas.assistant import (
    AnswerRead,
    AssistantStatus,
    ConversationDetail,
    ConversationRead,
    DecisionCreate,
    MessageCreate,
)
from app.schemas.common import RecordId

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post("/messages", response_model=AnswerRead, status_code=201)
def send_message(body: MessageCreate, service: AssistantSvc) -> AnswerRead:
    """Send a message and get the answer. Starts a conversation if none is given."""
    conversation_id, message = service.send_message(body.text, body.conversation_id)
    return AnswerRead(conversation_id=conversation_id, message=message)


@router.post("/actions/{action_id}/decision", response_model=AnswerRead)
def decide_action(
    action_id: RecordId, body: DecisionCreate, service: AssistantSvc
) -> AnswerRead:
    """Confirm or decline a change that the assistant proposed."""
    conversation_id, message = service.decide(action_id, body)
    return AnswerRead(conversation_id=conversation_id, message=message)


@router.get("/conversations", response_model=list[ConversationRead])
def list_conversations(service: AssistantSvc) -> list[ConversationRead]:
    """List the user's conversations, latest first."""
    return [
        ConversationRead.model_validate(conversation)
        for conversation in service.list_conversations()
    ]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: RecordId, service: AssistantSvc
) -> ConversationDetail:
    """Return one of the user's conversations with its messages."""
    return service.get_conversation(conversation_id)


@router.get("/status", response_model=AssistantStatus)
def get_status(service: AssistantSvc) -> AssistantStatus:
    """Show which parts of the assistant work."""
    return service.status()
