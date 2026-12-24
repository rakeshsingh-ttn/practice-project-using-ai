"""User domain service."""

from __future__ import annotations

from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.services.access_policy import STAFF_ROLES, Actor


class UserService:
    """User read operations for one authenticated user (the actor)."""

    def __init__(self, user_repository: UserRepository, actor: Actor) -> None:
        self._users = user_repository
        self._actor = actor

    def list_users(self) -> list[User]:
        """Return users the actor may see.

        Staff see everyone. Requesters see staff (to show who is assigned) and
        themselves, but never other requesters.
        """
        users = self._users.list_all()
        if self._actor.is_staff:
            return users
        return [
            user
            for user in users
            if user.role in STAFF_ROLES or user.id == self._actor.user_id
        ]
