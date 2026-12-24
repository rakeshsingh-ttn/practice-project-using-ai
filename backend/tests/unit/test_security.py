"""Password hashing and access token unit tests."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import ValidationError

from app.core.config import DEV_JWT_SECRET, Settings
from app.core.exceptions import UnauthorizedError
from app.core.security import (
    JWT_ALGORITHM,
    TOKEN_AUDIENCE,
    TOKEN_ISSUER,
    create_access_token,
    hash_password,
    read_access_token,
    verify_password,
)


def _token(secret: str = DEV_JWT_SECRET, **changes: object) -> str:
    """Build a valid token, then apply changes (None removes a claim)."""
    claims: dict[str, object] = {
        "sub": "7",
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        **changes,
    }
    present = {key: value for key, value in claims.items() if value is not None}
    return jwt.encode(present, secret, algorithm=JWT_ALGORITHM)


def test_password_round_trip() -> None:
    """A hash verifies only its own password and never contains it."""
    hashed = hash_password("correct horse")
    assert "correct horse" not in hashed
    assert verify_password("correct horse", hashed)
    assert not verify_password("wrong horse", hashed)


def test_password_over_72_bytes_is_rejected_not_truncated() -> None:
    """bcrypt ignores bytes after 72, so two long passwords could look equal."""
    with pytest.raises(ValueError, match="at most 72 bytes"):
        hash_password("a" * 73)
    assert not verify_password("a" * 73, hash_password("a" * 72))


def test_token_round_trip() -> None:
    """A fresh token identifies the user it was issued for."""
    assert read_access_token(create_access_token(7)) == 7


@pytest.mark.parametrize(
    "token",
    [
        pytest.param("not-a-token", id="garbage"),
        pytest.param(_token(secret="x" * 40), id="signed with another secret"),
        pytest.param(
            _token(exp=datetime.now(UTC) - timedelta(seconds=1)), id="expired"
        ),
        pytest.param(_token(exp=None), id="never expires"),
        pytest.param(_token(aud="another-app"), id="issued for another app"),
        pytest.param(_token(iss="someone-else"), id="issued by someone else"),
        pytest.param(_token(sub="alice"), id="user id is not a number"),
        pytest.param(
            jwt.encode({"sub": "7", "aud": TOKEN_AUDIENCE}, "", algorithm="none"),
            id="unsigned",
        ),
    ],
)
def test_bad_tokens_are_rejected(token: str) -> None:
    """Every kind of invalid token raises the same UnauthorizedError."""
    with pytest.raises(UnauthorizedError):
        read_access_token(token)


def test_production_refuses_the_development_secret() -> None:
    """The secret in the public repository must never sign production tokens."""
    with pytest.raises(ValidationError, match="JWT_SECRET must be set"):
        Settings(_env_file=None, APP_ENV="production")
    Settings(_env_file=None, APP_ENV="production", JWT_SECRET="y" * 40)
