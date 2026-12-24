"""UserService unit tests."""

from sqlalchemy.orm import Session

from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.services.access_policy import Actor, Role
from app.services.user_service import UserService


def test_list_users_returns_everyone_to_staff(db_session: Session) -> None:
    """Staff see all persisted users."""
    db_session.add(User(name="Alice", email="alice@example.com", role="agent"))
    db_session.flush()

    staff = Actor(user_id=1, role=Role.AGENT)
    service = UserService(UserRepository(db_session), staff)
    users = service.list_users()
    assert len(users) == 1
    assert users[0].email == "alice@example.com"
