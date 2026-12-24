"""Helpers for tests that talk to the assistant through the REST API."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.ticket import Ticket
from app.models.user import User
from tests.conftest import auth_headers
from tests.fakes import uses


class Chat:
    """One user's chat with the assistant."""

    def __init__(self, app: FastAPI, user: User) -> None:
        self.client = TestClient(app, headers=auth_headers(user.id))
        self.conversation_id: int | None = None

    def send(self, text: str) -> dict[str, Any]:
        response = self.client.post(
            "/api/v1/assistant/messages",
            json={"text": text, "conversation_id": self.conversation_id},
        )
        assert response.status_code == 201, response.text
        self.conversation_id = response.json()["conversation_id"]
        return response.json()["message"]

    def decide(self, action: dict[str, Any], decision: str, **more: Any) -> Any:
        response = self.client.post(
            f"/api/v1/assistant/actions/{action['id']}/decision",
            json={"decision": decision, **more},
        )
        assert response.status_code == 200, response.text
        return response.json()["message"]


def add_ticket(session: Session, owner: User, title: str, **values: Any) -> Ticket:
    fields = {
        "description": f"Details about: {title}",
        "priority": "medium",
        "status": "Open",
        "created_by": owner.id,
    }
    ticket = Ticket(title=title, **fields | values)
    session.add(ticket)
    session.commit()
    return ticket


def search(question: str) -> Any:
    return uses(("search_knowledge_base", {"question": question}))
