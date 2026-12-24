"""Login API integration tests."""

import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User

PASSWORD = "a-test-password"

PUBLIC_ROUTES = {("get", "/health"), ("post", "/api/v1/auth/login")}


@pytest.fixture
def dave(db_session: Session) -> User:
    """A customer who has a password."""
    user = User(
        name="Dave Customer",
        email="dave@example.com",
        role="requester",
        password_hash=hash_password(PASSWORD),
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _login(client: TestClient, email: str, password: str) -> tuple[int, dict]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    return response.status_code, response.json()


def test_login_returns_a_token_that_works(
    anonymous_client: TestClient,
    dave: User,
) -> None:
    """The token from login identifies the user on the next request."""
    status, body = _login(anonymous_client, " Dave@Example.com ", PASSWORD)
    assert status == 200
    assert body["user"] == {
        "id": dave.id,
        "name": "Dave Customer",
        "email": "dave@example.com",
        "role": "requester",
    }

    me = anonymous_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["id"] == dave.id


def test_failed_logins_look_the_same(
    anonymous_client: TestClient,
    dave: User,
    seed_users: list[User],
) -> None:
    """The reply never reveals whether an email has an account."""
    wrong_password = _login(anonymous_client, dave.email, "wrong")
    unknown_email = _login(anonymous_client, "nobody@example.com", PASSWORD)
    # Alice exists but has no password set.
    no_password_set = _login(anonymous_client, seed_users[0].email, PASSWORD)

    assert wrong_password[0] == 401
    assert wrong_password[1]["code"] == "INVALID_CREDENTIALS"
    assert wrong_password == unknown_email == no_password_set


def test_password_is_not_echoed_in_validation_errors(
    anonymous_client: TestClient,
) -> None:
    """A malformed login request must not reflect the password."""
    response = anonymous_client.post("/api/v1/auth/login", json={"password": PASSWORD})
    assert response.status_code == 422
    assert PASSWORD not in response.text


def test_every_route_requires_login(
    api_app: FastAPI,
    anonymous_client: TestClient,
) -> None:
    """Any route added later is covered too, unless it is listed as public."""
    checked = 0
    for path, operations in api_app.openapi()["paths"].items():
        for method in operations:
            if (method, path) in PUBLIC_ROUTES:
                continue
            url = re.sub(r"\{\w+\}", "1", path)
            response = anonymous_client.request(method, url, json={})
            assert response.status_code == 401, f"{method.upper()} {path} is open"
            checked += 1
    assert checked >= 14
