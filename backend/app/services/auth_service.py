"""Authentication use cases, shared by the REST API and the MCP server."""

from __future__ import annotations

from functools import lru_cache

from app.core.exceptions import UnauthorizedError
from app.core.security import (
    create_access_token,
    hash_password,
    read_access_token,
    verify_password,
)
from app.models.user import User
from app.repositories.user_repository import UserRepository


@lru_cache
def _decoy_hash() -> str:
    """Hash compared for unknown emails, so timing does not reveal accounts."""
    return hash_password("decoy-password-that-nobody-uses")


class AuthService:
    """Turns credentials into tokens and tokens into users."""

    def __init__(self, user_repository: UserRepository) -> None:
        self._users = user_repository

    def login(self, email: str, password: str) -> tuple[str, User]:
        """Return an access token and the user, or raise UnauthorizedError."""
        user = self._users.get_by_email(email.strip())
        stored = user.password_hash if user else None
        matches = verify_password(password, stored or _decoy_hash())
        if user is None or stored is None or not matches:
            # Same message for every case, so it does not reveal which was wrong.
            raise UnauthorizedError(
                "Incorrect email or password",
                code="INVALID_CREDENTIALS",
            )
        return create_access_token(user.id), user

    def user_from_token(self, token: str) -> User:
        """Return the current user for a valid token."""
        user = self._users.get_by_id(read_access_token(token))
        if user is None:
            raise UnauthorizedError("Your session is invalid or has expired")
        return user
