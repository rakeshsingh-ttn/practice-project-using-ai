"""Login schemas."""

from pydantic import BaseModel, Field, SecretStr

from app.schemas.user import UserRead


class LoginRequest(BaseModel):
    """Email and password submitted by the login form."""

    email: str = Field(min_length=1, max_length=255)
    password: SecretStr = Field(min_length=1, max_length=255)


class LoginResponse(BaseModel):
    """Bearer token plus the logged-in user."""

    access_token: str
    token_type: str = "bearer"
    user: UserRead
