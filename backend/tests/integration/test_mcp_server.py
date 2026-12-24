"""The MCP server and its client, over real HTTP with a real login token."""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.assistant.ticket_tools import TicketTools, TicketToolsError
from app.core import security
from app.core.security import create_access_token
from app.models.comment import Comment
from app.models.ticket import Ticket
from app.models.user import User
from app.services.ticket_service import TicketService

TICKET = {"title": "Login fails", "description": "Error 500", "priority": "high"}


@pytest.fixture
def dave(seed_customers: list[User]) -> User:
    return seed_customers[0]


@pytest.fixture
def erin(seed_customers: list[User]) -> User:
    return seed_customers[1]


def tools_for(url: str, user: User) -> TicketTools:
    return TicketTools(url, create_access_token(user.id))


def add_ticket(session: Session, owner: User, **values: Any) -> Ticket:
    fields = {
        "title": "Refund not received",
        "description": "I cancelled my plan",
        "priority": "medium",
        "status": "Open",
        "created_by": owner.id,
    }
    ticket = Ticket(**fields | values)
    session.add(ticket)
    session.commit()
    return ticket


def test_server_offers_the_five_ticket_tools(mcp_url: str, dave: User) -> None:
    tools = {tool.name: tool for tool in tools_for(mcp_url, dave).list_tools()}

    assert set(tools) == {
        "get_ticket_details",
        "search_tickets",
        "create_ticket",
        "add_ticket_comment",
        "update_ticket_status",
    }
    # Who is asking comes from the token, so no tool may accept a user.
    for tool in tools.values():
        assert not [name for name in tool.parameters["properties"] if "user" in name]


def test_customer_reads_their_ticket(
    mcp_url: str, db_session: Session, dave: User, seed_users: list[User]
) -> None:
    bob = seed_users[1]
    ticket = add_ticket(db_session, dave, status="In Progress", assigned_to=bob.id)
    db_session.add_all(
        [
            Comment(ticket_id=ticket.id, message="Any news?", created_by=dave.id),
            Comment(ticket_id=ticket.id, message="Checking", created_by=bob.id),
        ]
    )
    db_session.commit()

    outcome = tools_for(mcp_url, dave).call(
        "get_ticket_details", {"ticket_id": ticket.id}
    )

    assert outcome.ok
    assert outcome.data["status"] == "In Progress"
    assert outcome.data["assigned_to"] == "Bob Agent"
    assert outcome.data["allowed_next_statuses"] == ["Cancelled"]
    comments = [(c["author"], c["message"]) for c in outcome.data["comments"]]
    assert comments == [("you", "Any news?"), ("support", "Checking")]
    assert outcome.data["created_at"].endswith("Z")


@pytest.mark.parametrize(
    ("tool", "extra"),
    [
        ("get_ticket_details", {}),
        ("add_ticket_comment", {"comment": "Hello"}),
        ("update_ticket_status", {"status": "Cancelled"}),
    ],
)
def test_another_customers_ticket_looks_like_a_missing_one(
    mcp_url: str,
    db_session: Session,
    dave: User,
    erin: User,
    tool: str,
    extra: dict[str, str],
) -> None:
    hers = add_ticket(db_session, erin)
    tools = tools_for(mcp_url, dave)

    denied = tools.call(tool, {"ticket_id": hers.id, **extra})
    missing = tools.call(tool, {"ticket_id": 999_999, **extra})

    assert not denied.ok
    assert denied == missing
    assert denied.error_code == "TICKET_NOT_FOUND"
    db_session.refresh(hers)
    assert hers.status == "Open"
    assert hers.comments == []


def test_search_only_finds_visible_tickets(
    mcp_url: str, db_session: Session, dave: User, erin: User, seed_users: list[User]
) -> None:
    his = add_ticket(db_session, dave)
    hers = add_ticket(db_session, erin)

    def found_by(user: User) -> set[int]:
        outcome = tools_for(mcp_url, user).call("search_tickets", {"query": "refund"})
        return {ticket["id"] for ticket in outcome.data["tickets"]}

    assert found_by(dave) == {his.id}
    assert found_by(erin) == {hers.id}
    assert found_by(seed_users[0]) == {his.id, hers.id}


def test_search_understands_free_text(
    mcp_url: str, db_session: Session, dave: User
) -> None:
    refund = add_ticket(db_session, dave)
    login = add_ticket(db_session, dave, title="Login fails", description="Error 500")
    closed = add_ticket(db_session, dave, title="Old login issue", status="Closed")
    tools = tools_for(mcp_url, dave)

    def found(**arguments: Any) -> list[int]:
        return [
            ticket["id"]
            for ticket in tools.call("search_tickets", arguments).data["tickets"]
        ]

    assert found(query="is there any news about my refunds?") == [refund.id]
    assert set(found(query="login")) == {login.id, closed.id}
    assert found(query="login", active_only=True) == [login.id]
    assert found(query=f"TCK-{refund.id}")[0] == refund.id
    assert found(query="100% _ nothing like this") == []
    # The "s" and the "t" are in every ticket.
    assert found(query="Can't I get a student's discount?") == []
    assert len(found()) == 3


def test_search_ignores_case_in_every_language(
    mcp_url: str, db_session: Session, dave: User
) -> None:
    ticket = add_ticket(db_session, dave, title="Überweisung fehlt")
    tools = tools_for(mcp_url, dave)

    for query in ("Überweisung", "überweisung", "ÜBERWEISUNG"):
        found = tools.call("search_tickets", {"query": query}).data["tickets"]
        assert [match["id"] for match in found] == [ticket.id]


def test_very_long_text_can_be_searched(
    mcp_url: str, db_session: Session, dave: User
) -> None:
    ticket = add_ticket(db_session, dave)
    pasted_log = " ".join(str(number) for number in range(1000))

    found = tools_for(mcp_url, dave).call(
        "search_tickets", {"query": f"refund {pasted_log}"}
    )

    assert [match["id"] for match in found.data["tickets"]] == [ticket.id]


def test_number_that_no_ticket_can_have_is_harmless(
    mcp_url: str, db_session: Session, dave: User
) -> None:
    number = 98765432109876543210
    ticket = add_ticket(db_session, dave, description=f"Parcel {number} is lost")
    tools = tools_for(mcp_url, dave)

    for query in (f"parcel {number}", "parcel " + "9" * 5000):
        found = tools.call("search_tickets", {"query": query})
        assert [match["id"] for match in found.data["tickets"]] == [ticket.id]
    for ticket_id in (number, -number):
        missing = tools.call("get_ticket_details", {"ticket_id": ticket_id})
        assert missing.error_code == "TICKET_NOT_FOUND"


def test_created_ticket_belongs_to_the_token_owner(
    mcp_url: str, db_session: Session, dave: User, erin: User
) -> None:
    """Extra arguments cannot choose another owner or a starting status."""
    outcome = tools_for(mcp_url, dave).call(
        "create_ticket", {**TICKET, "created_by": erin.id, "status": "Closed"}
    )

    assert outcome.ok
    ticket = db_session.get(Ticket, outcome.data["id"])
    assert ticket is not None
    assert (ticket.created_by, ticket.status) == (dave.id, "Open")


def test_status_changes_follow_role_and_workflow(
    mcp_url: str, db_session: Session, dave: User
) -> None:
    ticket = add_ticket(db_session, dave)
    tools = tools_for(mcp_url, dave)

    def set_status(status: str) -> str:
        outcome = tools.call(
            "update_ticket_status", {"ticket_id": ticket.id, "status": status}
        )
        return outcome.data["status"] if outcome.ok else outcome.error_code

    assert set_status("In Progress") == "FORBIDDEN"
    assert set_status("Closed") == "INVALID_STATUS_TRANSITION"
    assert set_status("Cancelled") == "Cancelled"
    assert set_status("Cancelled") == "INVALID_STATUS_TRANSITION"


@pytest.mark.parametrize(
    "arguments",
    [
        {**TICKET, "title": "   "},
        {**TICKET, "priority": "urgent"},
        {"title": "No description", "priority": "low"},
    ],
)
def test_invalid_input_creates_nothing(
    mcp_url: str, db_session: Session, dave: User, arguments: dict[str, str]
) -> None:
    outcome = tools_for(mcp_url, dave).call("create_ticket", arguments)

    assert not outcome.ok
    assert db_session.query(Ticket).count() == 0


def test_invalid_expired_and_orphaned_tokens_are_rejected(
    mcp_url: str,
    db_session: Session,
    dave: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticket = add_ticket(db_session, dave)
    arguments = {"ticket_id": ticket.id}

    with pytest.raises(TicketToolsError):
        TicketTools(mcp_url, "not-a-token").call("get_ticket_details", arguments)

    deleted_user = TicketTools(mcp_url, create_access_token(999))
    outcome = deleted_user.call("get_ticket_details", arguments)
    assert outcome.error_code == "NOT_AUTHENTICATED"

    monkeypatch.setattr(security, "timedelta", lambda minutes: timedelta(minutes=-1))
    expired = TicketTools(mcp_url, create_access_token(dave.id))
    with pytest.raises(TicketToolsError):
        expired.call("get_ticket_details", arguments)


def test_role_change_applies_to_an_existing_token(
    mcp_url: str, db_session: Session, dave: User, erin: User
) -> None:
    hers = add_ticket(db_session, erin)
    tools = tools_for(mcp_url, dave)
    assert not tools.call("get_ticket_details", {"ticket_id": hers.id}).ok

    dave.role = "agent"
    db_session.commit()

    assert tools.call("get_ticket_details", {"ticket_id": hers.id}).ok


def test_internal_errors_do_not_leak_details(
    mcp_url: str, dave: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("connection string with password")

    monkeypatch.setattr(TicketService, "get", explode)
    outcome = tools_for(mcp_url, dave).call("get_ticket_details", {"ticket_id": 1})

    assert not outcome.ok
    assert "password" not in outcome.error


def test_stopped_server_means_nothing_ran() -> None:
    tools = TicketTools("http://127.0.0.1:9/mcp", "any")

    with pytest.raises(TicketToolsError) as caught:
        tools.call("create_ticket", TICKET)

    assert caught.value.may_have_run is False


def test_timeout_means_the_change_may_have_happened(
    mcp_url: str, db_session: Session, dave: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    create = TicketService.create

    def slow_create(self: TicketService, data: Any) -> Ticket:
        ticket = create(self, data)
        time.sleep(1)
        return ticket

    monkeypatch.setattr(TicketService, "create", slow_create)
    tools = TicketTools(mcp_url, create_access_token(dave.id), timeout_seconds=0.5)

    with pytest.raises(TicketToolsError) as caught:
        tools.call("create_ticket", TICKET)

    assert caught.value.may_have_run is True
    assert db_session.query(Ticket).count() == 1
