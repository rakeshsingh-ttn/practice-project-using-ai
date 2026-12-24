"""FastAPI dependency providers."""

from collections.abc import Generator
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.exceptions import UnauthorizedError
from app.db.session import get_session
from app.models.user import User
from app.repositories.comment_repository import CommentRepository
from app.repositories.ticket_repository import TicketRepository
from app.repositories.user_repository import UserRepository
from app.services.access_policy import Actor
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
