"""Assistant use cases: conversations, messages and decisions about changes.

This service owns the database transactions. It commits before every call to the
language model or the MCP server, so the database is never locked while it waits. That
matters because the MCP server writes to the same database.
"""

from __future__ import annotations

import builtins
import logging
from datetime import datetime

from sqlalchemy.orm import Session

from app.assistant import actions
from app.assistant.actions import (
    CREATE_TICKET,
    Action,
    ActionStatus,
    SimilarTicket,
    read_decision,
)
from app.assistant.knowledge import KnowledgeBase, KnowledgeBaseError
from app.assistant.llm import LanguageModel, MissingModel, user_said
from app.assistant.memory import ASSISTANT, USER, recall, summarize_if_long
from app.assistant.prompts import SUMMARIZE, build_instructions
from app.assistant.ticket_tools import TicketTools, TicketToolsError
from app.assistant.workflow import TurnContext, TurnResult, run_turn
from app.core.exceptions import (
    BusinessValidationError,
    ConflictError,
    NotFoundError,
)
from app.models.conversation import AssistantAction, Conversation, Message
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.assistant import (
    ActionRead,
    AssistantStatus,
    ComponentStatus,
    ConversationDetail,
    DecisionCreate,
    FieldRead,
    MessageRead,
    SimilarTicketRead,
    SourceRead,
)
from app.services.access_policy import Actor
from app.utils.text import shorten

logger = logging.getLogger(__name__)

MAX_LISTED = 50
TITLE_CHARS = 60
_OFFERED_TICKET = Action(CREATE_TICKET, {}, "")
# The user said yes, and it was done or may have been done.
_CARRIED_OUT = {ActionStatus.RUNNING, ActionStatus.DONE, ActionStatus.UNKNOWN}


class AssistantService:
    """The support assistant, acting for one authenticated user."""

    def __init__(
        self,
        conversations: ConversationRepository,
        session: Session,
        actor: Actor,
        *,
        model: LanguageModel,
        knowledge: KnowledgeBase,
        tickets: TicketTools,
    ) -> None:
        self._conversations = conversations
        self._session = session
        self._actor = actor
        self._model = model
        self._knowledge = knowledge
        self._tickets = tickets

    # --- Conversations ---------------------------------------------------------

    def list_conversations(self) -> builtins.list[Conversation]:
        """Return the user's own conversations, latest first."""
        return self._conversations.list(self._actor.user_id, MAX_LISTED)

    def get_conversation(self, conversation_id: int) -> ConversationDetail:
        """Return one of the user's conversations with all messages."""
        conversation = self._owned_conversation(conversation_id)
        stored = {a.id: a for a in self._conversations.actions(conversation.id)}
        return ConversationDetail(
            id=conversation.id,
            title=conversation.title,
            updated_at=conversation.updated_at,
            messages=[
                _message_read(message, stored.get(message.action_id or 0))
                for message in self._conversations.messages(conversation.id)
            ],
        )

    # --- Messages ----------------------------------------------------------------

    def send_message(
        self, text: str, conversation_id: int | None
    ) -> tuple[int, MessageRead]:
        """Answer a message and return the conversation id with the answer."""
        if conversation_id is None:
            conversation = self._conversations.create(
                self._actor.user_id, shorten(text, TITLE_CHARS)
            )
        else:
            conversation = self._owned_conversation(conversation_id)

        waiting = self._waiting_action(conversation)
        decision = actions.read_decision(text, _to_action(waiting)) if waiting else None
        now = datetime.now().astimezone()
        memory = recall(self._conversations, conversation, text, now)
        shown = self._already_shown(conversation)
        # In any conversation, because the assistant remembers the earlier ones.
        changed_before = self._conversations.has_action(
            self._actor.user_id, _CARRIED_OUT
        )
        said = self._said(conversation, text)
        self._conversations.add_message(conversation, USER, text)
        if waiting and decision is None:
            # The user went on to something else, so an old "yes" must not count.
            self._conversations.change_action_status(
                waiting.id, ActionStatus.PENDING, ActionStatus.CANCELLED
            )
        self._session.commit()
        if waiting and decision:
            return self._decide(conversation, waiting, decision)

        context = self._context(
            build_instructions(is_staff=self._actor.is_staff, now=now, memory=memory),
            shown,
            said,
            changed_before,
        )
        # Reading above started a new transaction; end it before the slow part.
        saved_id = conversation.id
        self._session.rollback()
        result = run_turn(context, [*memory.recent, user_said(text)])
        conversation = self._owned_conversation(saved_id)
        answer = self._save_answer(conversation, result)
        self._summarize(conversation)
        return saved_id, answer

    def decide(
        self, action_id: int, decision: DecisionCreate
    ) -> tuple[int, MessageRead]:
        """Carry out or drop a proposed change, as the user decided."""
        stored = self._conversations.get_action(action_id, self._actor.user_id)
        if stored is None:
            raise NotFoundError("This request does not exist", code="ACTION_NOT_FOUND")
        conversation = self._owned_conversation(stored.conversation_id)
        if decision.decision == "add_to_existing":
            stored = self._use_existing(conversation, stored, decision.ticket_id)
            return self._decide(conversation, stored, "confirm")
        return self._decide(conversation, stored, decision.decision)

    def _decide(
        self,
        conversation: Conversation,
        stored: AssistantAction,
        decision: actions.Decision,
    ) -> tuple[int, MessageRead]:
        conversation_id, action_id = conversation.id, stored.id
        action = _to_action(stored)
        after = (
            ActionStatus.RUNNING if decision == "confirm" else ActionStatus.CANCELLED
        )
        self._claim(action_id, after)
        self._session.commit()

        result = run_turn(self._context(""), [], action=action, decision=decision)

        if result.result:
            stored.status = result.result.status
            stored.ticket_id = result.result.ticket_id
        # When nothing was sent, the user can try the same change again.
        again = result.result and result.result.status == ActionStatus.PENDING
        conversation = self._owned_conversation(conversation_id)
        return conversation_id, self._save_answer(
            conversation, result, again=stored if again else None
        )

    def _claim(self, action_id: int, after: ActionStatus) -> None:
        """Make sure that a change is decided once, even after a double click."""
        if not self._conversations.change_action_status(
            action_id, ActionStatus.PENDING, after
        ):
            self._session.rollback()
            raise ConflictError(
                "This request was already answered", code="ACTION_ALREADY_DECIDED"
            )

    def _use_existing(
        self, conversation: Conversation, stored: AssistantAction, ticket_id: int | None
    ) -> AssistantAction:
        """Replace "create a ticket" by "comment on the similar ticket"."""
        similar = {t["id"]: SimilarTicket(**t) for t in stored.similar}
        if ticket_id not in similar:
            raise BusinessValidationError(
                "This ticket was not offered", code="NOT_OFFERED", field="ticket_id"
            )
        self._claim(stored.id, ActionStatus.CANCELLED)
        comment = actions.as_comment(_to_action(stored), similar[ticket_id])
        return self._store_action(conversation, comment)

    def _save_answer(
        self,
        conversation: Conversation,
        result: TurnResult,
        again: AssistantAction | None = None,
    ) -> MessageRead:
        action = again
        if result.proposal:
            action = self._store_action(conversation, result.proposal)
        message = self._conversations.add_message(
            conversation,
            ASSISTANT,
            result.text,
            details={
                "sources": [
                    {
                        "number": number,
                        "document": source.source,
                        "heading": source.heading,
                        "text": source.text,
                    }
                    for number, source in result.sources.items()
                ],
                "trace": result.trace,
                "tickets": {str(key): title for key, title in result.tickets.items()},
            },
            action_id=action.id if action else None,
        )
        self._session.commit()
        return _message_read(message, action)

    def _store_action(
        self, conversation: Conversation, action: Action
    ) -> AssistantAction:
        return self._conversations.add_action(
            AssistantAction(
                conversation_id=conversation.id,
                tool=action.tool,
                arguments=action.arguments,
                ticket_title=action.ticket_title,
                similar=actions.similar_as_json(action),
                must_choose=action.must_choose,
                status=ActionStatus.PENDING,
            )
        )

    def _summarize(self, conversation: Conversation) -> None:
        """Shorten the memory of a long conversation, now that the answer is saved."""
        conversation_id = conversation.id
        summary = summarize_if_long(
            self._conversations, conversation, self._model, SUMMARIZE
        )
        if summary:
            conversation = self._owned_conversation(conversation_id)
            conversation.summary, conversation.summarized_until = summary
            self._session.commit()

    # --- Status --------------------------------------------------------------------

    def status(self) -> AssistantStatus:
        """Check each part. The model is not called, because calls are limited."""
        has_model = not isinstance(self._model, MissingModel)
        try:
            # A real search also loads the embedding model, which takes a moment.
            self._knowledge.search("ticket status")
            count = self._knowledge.passage_count()
            knowledge = ComponentStatus(ok=True, detail=f"{count} passages")
        except KnowledgeBaseError as exc:
            knowledge = ComponentStatus(ok=False, detail=str(exc))
        try:
            names = ", ".join(tool.name for tool in self._tickets.list_tools())
            ticket_tools = ComponentStatus(ok=True, detail=names)
        except TicketToolsError as exc:
            ticket_tools = ComponentStatus(ok=False, detail=str(exc))
        return AssistantStatus(
            model=ComponentStatus(
                ok=has_model,
                detail=self._model.name if has_model else "GEMINI_API_KEY is not set",
            ),
            knowledge_base=knowledge,
            ticket_tools=ticket_tools,
        )

    # --- Helpers ---------------------------------------------------------------------

    def _context(
        self,
        instructions: str,
        already_shown: frozenset[int] = frozenset(),
        said: str | None = None,
        changed_before: bool = False,
    ) -> TurnContext:
        return TurnContext(
            model=self._model,
            knowledge=self._knowledge,
            tickets=self._tickets,
            instructions=instructions,
            already_shown=already_shown,
            said=said,
            changed_before=changed_before,
        )

    def _owned_conversation(self, conversation_id: int) -> Conversation:
        """Return the conversation, or the same error whether it is missing or not."""
        conversation = self._conversations.get(conversation_id, self._actor.user_id)
        if conversation is None:
            raise NotFoundError("Conversation not found", code="CONVERSATION_NOT_FOUND")
        return conversation

    def _waiting_action(self, conversation: Conversation) -> AssistantAction | None:
        """Return the change that the latest message asks about, if any."""
        messages = self._conversations.messages(conversation.id)
        if not messages or messages[-1].action_id is None:
            return None
        action = self._conversations.get_action(
            messages[-1].action_id, self._actor.user_id
        )
        return action if action and action.status == ActionStatus.PENDING else None

    def _already_shown(self, conversation: Conversation) -> frozenset[int]:
        return frozenset(
            ticket["id"]
            for action in self._conversations.actions(conversation.id)
            for ticket in action.similar
        )

    def _said(self, conversation: Conversation, new_message: str) -> str | None:
        """Return the user's words, or None if a ticket needs no more of them.

        That is so after a question for details, and when the user accepts the ticket
        that was offered because the documents do not answer their question.
        """
        messages = self._conversations.messages(conversation.id)
        last_trace = messages[-1].details.get("trace", []) if messages else []
        last_steps = {entry["kind"] for entry in last_trace}
        says_yes = read_decision(new_message, _OFFERED_TICKET) == "confirm"
        if "details" in last_steps or ("knowledge" in last_steps and says_yes):
            return None
        earlier = [message.text for message in messages if message.role == USER]
        return "\n".join([*earlier, new_message])


def _to_action(stored: AssistantAction) -> Action:
    return Action(
        tool=stored.tool,
        arguments=stored.arguments,
        ticket_title=stored.ticket_title,
        similar=tuple(SimilarTicket(**ticket) for ticket in stored.similar),
        must_choose=stored.must_choose,
    )


def _message_read(message: Message, stored: AssistantAction | None) -> MessageRead:
    action = None
    if stored:
        change = _to_action(stored)
        action = ActionRead(
            id=stored.id,
            tool=stored.tool,
            status=stored.status,
            confirm_label=actions.confirm_label(change),
            fields=[
                FieldRead(label=label, value=value)
                for label, value in actions.fields(change)
            ],
            similar_tickets=[SimilarTicketRead(**ticket) for ticket in stored.similar],
        )
    return MessageRead.model_validate(
        {
            "id": message.id,
            "role": message.role,
            "text": message.text,
            "created_at": message.created_at,
            "sources": [
                SourceRead(**source) for source in message.details.get("sources", [])
            ],
            "trace": message.details.get("trace", []),
            "action": action,
        }
    )
