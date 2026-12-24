"""Users API endpoints."""

from fastapi import APIRouter

from app.api.deps import UserSvc
from app.schemas.user import UserRead

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserRead])
def list_users(service: UserSvc) -> list[UserRead]:
    """List the users the caller may see (names for assignees and comments)."""
    users = service.list_users()
    return [UserRead.model_validate(user) for user in users]
