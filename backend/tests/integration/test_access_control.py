"""What a customer can and cannot do. The server decides, not the frontend."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.user import User
from tests.conftest import auth_headers

NEW_TICKET = {"title": "Cannot print", "description": "Nothing", "priority": "low"}


@pytest.fixture
def dave(seed_customers: list[User]) -> dict[str, str]:
    """Headers for Dave, a customer."""
    return auth_headers(seed_customers[0].id)


@pytest.fixture
def erin(seed_customers: list[User]) -> dict[str, str]:
    """Headers for Erin, another customer."""
    return auth_headers(seed_customers[1].id)


def _create(client: TestClient, headers: dict[str, str], title: str) -> int:
    response = client.post(
        "/api/v1/tickets",
        json={**NEW_TICKET, "title": title},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def _set_status(
    client: TestClient, ticket_id: int, status: str, headers: dict[str, str] | None
) -> int:
    """headers=None acts as Alice, the support agent."""
    return client.patch(
        f"/api/v1/tickets/{ticket_id}/status",
        json={"status": status},
        headers=headers,
    ).status_code


def test_customer_cannot_reach_another_customers_ticket(
    db_client: TestClient,
    dave: dict[str, str],
    erin: dict[str, str],
) -> None:
    """Every operation on it answers exactly as if the ticket did not exist."""
    erins = _create(db_client, erin, "Private to Erin")
    missing = 99999

    def attempts(ticket_id: int) -> list[tuple[int, dict]]:
        url = f"/api/v1/tickets/{ticket_id}"
        responses = [
            db_client.get(url, headers=dave),
            db_client.patch(url, json={"title": "Hijacked"}, headers=dave),
            db_client.patch(
                f"{url}/status", json={"status": "Cancelled"}, headers=dave
            ),
            db_client.post(f"{url}/comments", json={"message": "Hi"}, headers=dave),
        ]
        return [(r.status_code, r.json()) for r in responses]

    assert attempts(erins) == attempts(missing)
    assert {status for status, _ in attempts(erins)} == {404}

    untouched = db_client.get(f"/api/v1/tickets/{erins}", headers=erin).json()
    assert untouched["title"] == "Private to Erin"
    assert untouched["status"] == "Open"
    assert untouched["comments"] == []


def test_customer_lists_only_contain_their_own_tickets(
    db_client: TestClient,
    seed_customers: list[User],
    dave: dict[str, str],
    erin: dict[str, str],
) -> None:
    """Asking for someone else's tickets by filter does not widen the search."""
    daves = _create(db_client, dave, "Printer problem from Dave")
    _create(db_client, erin, "Printer problem from Erin")

    for params in (
        {},
        {"q": "printer"},
        {"created_by": seed_customers[1].id},
    ):
        found = db_client.get("/api/v1/tickets", params=params, headers=dave).json()
        assert [item["id"] for item in found["items"]] == [daves], params
        assert found["total"] == 1

    stats = db_client.get("/api/v1/tickets/stats", headers=dave).json()
    assert stats["by_status"] == {"Open": 1}

    export = db_client.get("/api/v1/tickets/export", headers=dave).text
    assert "Printer problem from Dave" in export
    assert "Erin" not in export

    everything = db_client.get("/api/v1/tickets").json()
    assert everything["total"] == 2, "support staff still see every ticket"


def test_customer_can_cancel_and_close_but_not_work_tickets(
    db_client: TestClient,
    dave: dict[str, str],
) -> None:
    """Customers withdraw or confirm; staff move tickets through the workflow."""
    ticket = _create(db_client, dave, "Lifecycle")
    assert _set_status(db_client, ticket, "In Progress", dave) == 403
    assert _set_status(db_client, ticket, "Closed", dave) == 409, "not resolved yet"

    assert _set_status(db_client, ticket, "In Progress", None) == 200
    assert _set_status(db_client, ticket, "Resolved", dave) == 403
    assert _set_status(db_client, ticket, "Resolved", None) == 200
    assert _set_status(db_client, ticket, "Closed", dave) == 200

    other = _create(db_client, dave, "Changed my mind")
    assert _set_status(db_client, other, "Cancelled", dave) == 200
    assert _set_status(db_client, other, "Cancelled", dave) == 409


def test_customer_cannot_change_triage_fields(
    db_client: TestClient,
    seed_users: list[User],
    dave: dict[str, str],
) -> None:
    """Customers can fix their text, but not the priority or assignee."""
    ticket = _create(db_client, dave, "Typo")
    url = f"/api/v1/tickets/{ticket}"

    fixed = db_client.patch(url, json={"title": "Fixed typo"}, headers=dave)
    assert fixed.status_code == 200

    for change in ({"priority": "high"}, {"assigned_to": seed_users[0].id}):
        response = db_client.patch(url, json=change, headers=dave)
        assert response.status_code == 403, change
        assert response.json()["code"] == "FORBIDDEN"

    assigned = db_client.post(
        "/api/v1/tickets",
        json={**NEW_TICKET, "assigned_to": seed_users[0].id},
        headers=dave,
    )
    assert assigned.status_code == 403

    after = db_client.get(url).json()
    assert (after["priority"], after["assigned_to"]) == ("low", None)


def test_customer_cannot_list_other_customers(
    db_client: TestClient,
    dave: dict[str, str],
) -> None:
    """Customers see support staff and themselves only."""
    users = db_client.get("/api/v1/users", headers=dave).json()
    assert [user["name"] for user in users] == [
        "Alice Agent",
        "Bob Agent",
        "Dave Customer",
    ]


def test_unknown_role_gets_the_least_access(
    db_client: TestClient,
    db_session: Session,
    dave: dict[str, str],
) -> None:
    """A mistyped role must not turn into staff access."""
    ticket = _create(db_client, dave, "Private to Dave")
    odd = User(name="Odd", email="odd@example.com", role="Agent ")
    db_session.add(odd)
    db_session.commit()

    response = db_client.get(f"/api/v1/tickets/{ticket}", headers=auth_headers(odd.id))
    assert response.status_code == 404
