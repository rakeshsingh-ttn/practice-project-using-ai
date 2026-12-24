"""Login endpoints."""

from fastapi import APIRouter

from app.api.deps import AuthSvc, CurrentUser
from app.schemas.auth import LoginRequest, LoginResponse
from app.schemas.user import UserRead

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, service: AuthSvc) -> LoginResponse:
    """Exchange an email and password for a bearer token."""
    token, user = service.login(body.email, body.password.get_secret_value())
    return LoginResponse(access_token=token, user=UserRead.model_validate(user))


@router.get("/me", response_model=UserRead)
def me(user: CurrentUser) -> UserRead:
    """Return the logged-in user."""
    return UserRead.model_validate(user)
