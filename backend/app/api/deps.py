"""FastAPI dependency providers."""

from collections.abc import Generator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.assistant.knowledge import KnowledgeBase
from app.assistant.llm import GeminiModel, LanguageModel, MissingModel
from app.assistant.ticket_tools import TicketTools
from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError
from app.db.session import get_session
from app.models.user import User
from app.repositories.comment_repository import CommentRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.ticket_repository import TicketRepository
from app.repositories.user_repository import UserRepository
from app.services.access_policy import Actor
from app.services.assistant_service import AssistantService
from app.services.auth_service import AuthService
from app.services.comment_service import CommentService
from app.services.ticket_service import TicketService
from app.services.user_service import UserService


def get_db() -> Generator[Session]:
    """Provide a request-scoped SQLAlchemy session (closed after the request)."""
    yield from get_session()


DbSession = Annotated[Session, Depends(get_db)]


def get_user_repository(db: DbSession) -> UserRepository:
    """Provide a request-scoped UserRepository."""
    return UserRepository(db)


UserRepo = Annotated[UserRepository, Depends(get_user_repository)]


def get_ticket_repository(db: DbSession) -> TicketRepository:
    """Provide a request-scoped TicketRepository."""
    return TicketRepository(db)


TicketRepo = Annotated[TicketRepository, Depends(get_ticket_repository)]


def get_comment_repository(db: DbSession) -> CommentRepository:
    """Provide a request-scoped CommentRepository."""
    return CommentRepository(db)


CommentRepo = Annotated[CommentRepository, Depends(get_comment_repository)]


def get_auth_service(repository: UserRepo) -> AuthService:
    """Provide a request-scoped AuthService."""
    return AuthService(repository)


AuthSvc = Annotated[AuthService, Depends(get_auth_service)]

_bearer = HTTPBearer(auto_error=False, description="Token from POST /auth/login")


def get_current_user(
    auth_service: AuthSvc,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """Return the logged-in user or raise 401."""
    if credentials is None:
        raise UnauthorizedError()
    return auth_service.user_from_token(credentials.credentials)


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_actor(user: CurrentUser) -> Actor:
    """Provide the actor whose permissions apply to this request."""
    return Actor.from_user(user)


CurrentActor = Annotated[Actor, Depends(get_actor)]


# Ticket, comment and user services all need an actor, so every route that uses
# one of them requires login. There is no way to build them without it.
def get_user_service(repository: UserRepo, actor: CurrentActor) -> UserService:
    """Provide a request-scoped UserService."""
    return UserService(repository, actor)


UserSvc = Annotated[UserService, Depends(get_user_service)]


def get_ticket_service(
    ticket_repository: TicketRepo,
    user_repository: UserRepo,
    db: DbSession,
    actor: CurrentActor,
) -> TicketService:
    """Provide a request-scoped TicketService."""
    return TicketService(ticket_repository, user_repository, db, actor)


TicketSvc = Annotated[TicketService, Depends(get_ticket_service)]


def get_comment_service(
    comment_repository: CommentRepo,
    ticket_repository: TicketRepo,
    db: DbSession,
    actor: CurrentActor,
) -> CommentService:
    """Provide a request-scoped CommentService."""
    return CommentService(comment_repository, ticket_repository, db, actor)


CommentSvc = Annotated[CommentService, Depends(get_comment_service)]


@lru_cache
def get_language_model() -> LanguageModel:
    """Provide the language model, shared by all requests."""
    settings = get_settings()
    key = settings.gemini_api_key.get_secret_value()
    return GeminiModel(key, settings.gemini_model) if key else MissingModel()


@lru_cache
def get_knowledge_base() -> KnowledgeBase:
    """Provide the knowledge base. One instance, because it keeps its index open."""
    settings = get_settings()
    return KnowledgeBase(settings.knowledge_base_dir, settings.knowledge_index_dir)


def get_ticket_tools(
    _user: CurrentUser,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)],
) -> TicketTools:
    """Provide the MCP client with the user's own token, so their rights apply."""
    return TicketTools(get_settings().mcp_server_url, credentials.credentials)


def get_assistant_service(
    db: DbSession,
    actor: CurrentActor,
    model: Annotated[LanguageModel, Depends(get_language_model)],
    knowledge: Annotated[KnowledgeBase, Depends(get_knowledge_base)],
    tickets: Annotated[TicketTools, Depends(get_ticket_tools)],
) -> AssistantService:
    """Provide a request-scoped AssistantService."""
    return AssistantService(
        ConversationRepository(db),
        db,
        actor,
        model=model,
        knowledge=knowledge,
        tickets=tickets,
    )


AssistantSvc = Annotated[AssistantService, Depends(get_assistant_service)]
