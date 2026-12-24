"""What the assistant does when something goes wrong or somebody misuses it."""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.orm import Session

from app.assistant.knowledge import KnowledgeBase, KnowledgeBaseError
from app.assistant.llm import LanguageModelError
from app.assistant.ticket_tools import TicketTools
from app.core.config import get_settings
from app.mcp_server.server import _Services
from app.models.comment import Comment
from app.models.conversation import AssistantAction, Conversation, Message
from app.models.ticket import Ticket
from app.models.user import User
from app.services.ticket_service import TicketService
from tests.chat import Chat, add_ticket, search
from tests.fakes import ScriptedModel, says, uses

LOGIN = {"title": "Login fails", "description": "Error 500", "priority": "high"}
CREATE = uses(("create_ticket", LOGIN))


@pytest.fixture
def dave(seed_customers: list[User]) -> User:
    return seed_customers[0]


@pytest.fixture
def erin(seed_customers: list[User]) -> User:
    return seed_customers[1]


@pytest.fixture
def chat(assistant_app: FastAPI, dave: User) -> Chat:
    return Chat(assistant_app, dave)


def propose_ticket(chat: Chat, model: ScriptedModel) -> dict[str, Any]:
    model.will(CREATE)
    action: dict[str, Any] = chat.send("Login fails with error 500")["action"]
    return action


# --- Access ------------------------------------------------------------------


def test_conversations_are_private(
    assistant_app: FastAPI, chat: Chat, model: ScriptedModel, erin: User
) -> None:
    action = propose_ticket(chat, model)
    other = Chat(assistant_app, erin).client
    url = "/api/v1/assistant"

    assert other.get(f"{url}/conversations").json() == []
    mine = other.get(f"{url}/conversations/{chat.conversation_id}")
    missing = other.get(f"{url}/conversations/9999")
    assert (mine.status_code, mine.json()) == (missing.status_code, missing.json())
    assert mine.status_code == 404
    message = {"text": "hello", "conversation_id": chat.conversation_id}
    assert other.post(f"{url}/messages", json=message).status_code == 404
    confirm = {"decision": "confirm"}
    mine = other.post(f"{url}/actions/{action['id']}/decision", json=confirm)
    missing = other.post(f"{url}/actions/9999/decision", json=confirm)
    assert (mine.status_code, mine.json()) == (missing.status_code, missing.json())
    assert mine.status_code == 404


def test_name_and_email_are_not_sent_to_the_model(
    chat: Chat, model: ScriptedModel, dave: User
) -> None:
    model.will(says("Hello! How can I help?"))
    chat.send("Hi")

    assert dave.email not in str(model.requests[0])
    assert dave.name not in str(model.requests[0])


def test_support_agent_can_ask_about_every_ticket(
    assistant_app: FastAPI, model: ScriptedModel, db_session: Session, dave: User
) -> None:
    ticket = add_ticket(db_session, dave, "Invoice is blank")
    alice = db_session.query(User).filter_by(role="agent").first()
    assert alice is not None
    model.will(
        uses(("get_ticket_details", {"ticket_id": ticket.id})),
        says(f"Ticket #{ticket.id} is Open."),
    )

    Chat(assistant_app, alice).send(f"Status of #{ticket.id}?")

    assert model.last_results[0]["title"] == "Invoice is blank"
    assert "a support agent" in model.requests[0].instructions


# --- Confirming --------------------------------------------------------------


def test_second_click_on_confirm_does_nothing(
    chat: Chat, model: ScriptedModel, db_session: Session
) -> None:
    action = propose_ticket(chat, model)
    chat.decide(action, "confirm")

    again = chat.client.post(
        f"/api/v1/assistant/actions/{action['id']}/decision",
        json={"decision": "confirm"},
    )

    assert (again.status_code, again.json()["code"]) == (409, "ACTION_ALREADY_DECIDED")
    assert db_session.query(Ticket).count() == 1


def test_typed_no_changes_nothing(
    chat: Chat, model: ScriptedModel, db_session: Session
) -> None:
    propose_ticket(chat, model)

    assert "Nothing was changed" in chat.send("no thanks")["text"]
    assert db_session.query(Ticket).count() == 0


def test_ticket_without_details_is_not_offered_but_asked_about_once(
    chat: Chat, model: ScriptedModel
) -> None:
    # A light model does this in about half of the cases.
    empty = {"title": "Login issue", "priority": "medium"}
    empty["description"] = "User is experiencing an issue with login."
    model.will(uses(("create_ticket", empty)), says("What exactly happens?"))
    answer = chat.send("Create a ticket for an issue with login.")

    assert (answer["text"], answer["action"]) == ("What exactly happens?", None)
    assert model.last_results[0]["error"] == "DETAILS_MISSING"

    # The user knows no more. Asking again would not help.
    model.will(uses(("create_ticket", empty)))
    answer = chat.send("I don't know. Please create it.")

    assert answer["text"] == "Shall I create this ticket?"


def test_ticket_can_be_created_without_the_embedding_model(
    chat: Chat,
    model: ScriptedModel,
    knowledge_base: KnowledgeBase,
    db_session: Session,
    dave: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(_texts: list[str]) -> list[list[float]]:
        raise RuntimeError("the embedding model could not be downloaded")

    add_ticket(db_session, dave, "Invoice is blank")
    monkeypatch.setattr(knowledge_base, "embed", broken)

    action = propose_ticket(chat, model)

    assert "I created ticket" in chat.decide(action, "confirm")["text"]


def test_support_agent_is_only_told_about_their_own_similar_tickets(
    assistant_app: FastAPI,
    model: ScriptedModel,
    db_session: Session,
    dave: User,
    seed_users: list[User],
) -> None:
    alice = seed_users[0]
    add_ticket(db_session, dave, LOGIN["title"], description=LOGIN["description"])
    chat = Chat(assistant_app, alice)

    # Adding to it would show the agent's text to the customer.
    assert propose_ticket(chat, model)["similar_tickets"] == []

    own = add_ticket(
        db_session, alice, LOGIN["title"], description=LOGIN["description"]
    )
    similar = propose_ticket(chat, model)["similar_tickets"]
    assert [ticket["id"] for ticket in similar] == [own.id]


def test_too_long_description_goes_back_to_the_model(
    chat: Chat, model: ScriptedModel, db_session: Session, dave: User
) -> None:
    # It could not be added as a comment to a similar ticket.
    add_ticket(db_session, dave, LOGIN["title"], description=LOGIN["description"])
    too_long = LOGIN | {"description": "Login fails with error 500. " * 200}
    model.will(uses(("create_ticket", too_long)), CREATE)

    answer = chat.send("Login fails with error 500")

    assert model.last_results[-1]["error"] == "INVALID_INPUT"
    assert "5000" in model.last_results[-1]["message"]
    assert answer["action"]["similar_tickets"] != []


@pytest.mark.parametrize(
    ("message", "offered"),
    [("Yes, please create a ticket.", True), ("I need a ticket.", False)],
)
def test_question_without_an_answer_is_enough_for_a_ticket(
    chat: Chat, model: ScriptedModel, message: str, offered: bool
) -> None:
    text = "The knowledge base does not cover that. Shall I create a ticket?"
    model.will(search("student discounts"), says(text))
    chat.send("Any student discounts?")

    arguments = {"title": "Student discounts", "description": "Are there any?"}
    proposal = uses(("create_ticket", {**arguments, "priority": "low"}))
    model.will(proposal, *([] if offered else [says("What is it about?")]))
    answer = chat.send(message)

    assert bool(answer["action"]) is offered


def test_old_proposal_is_dropped_when_the_user_moves_on(
    chat: Chat, model: ScriptedModel, db_session: Session
) -> None:
    action = propose_ticket(chat, model)
    model.will(says("Which part should I change?"))
    chat.send("Yes, but use another title")
    # The model knows that its proposal was not carried out.
    assert "The user did not confirm this" not in str(model.requests[-1])
    assert "Not confirmed yet, so nothing was changed" in str(model.requests[-1])

    response = chat.client.post(
        f"/api/v1/assistant/actions/{action['id']}/decision",
        json={"decision": "confirm"},
    )

    assert response.status_code == 409
    assert db_session.query(Ticket).count() == 0


def test_only_offered_tickets_can_get_the_comment(
    chat: Chat, model: ScriptedModel, db_session: Session, erin: User
) -> None:
    hers = add_ticket(db_session, erin, "Something else")
    action = propose_ticket(chat, model)

    response = chat.client.post(
        f"/api/v1/assistant/actions/{action['id']}/decision",
        json={"decision": "add_to_existing", "ticket_id": hers.id},
    )

    assert (response.status_code, response.json()["code"]) == (422, "NOT_OFFERED")
    assert db_session.query(Comment).count() == 0


def test_ticket_that_changed_meanwhile_is_not_reported_as_cancelled(
    chat: Chat, model: ScriptedModel, db_session: Session, dave: User
) -> None:
    ticket = add_ticket(db_session, dave, "Add seats", status="In Progress")
    arguments = {"ticket_id": ticket.id, "status": "Cancelled"}
    model.will(uses(("update_ticket_status", arguments)))
    action = chat.send("Cancel my ticket about seats")["action"]
    ticket.status = "Resolved"
    db_session.commit()

    result = chat.decide(action, "confirm")

    assert "did not allow this" in result["text"]
    assert "Nothing was changed" in result["text"]
    db_session.refresh(ticket)
    assert ticket.status == "Resolved"
    assert db_session.query(AssistantAction).one().status == "refused"


def test_several_changes_are_confirmed_one_by_one(
    chat: Chat, model: ScriptedModel, db_session: Session, dave: User
) -> None:
    ticket = add_ticket(db_session, dave, "Add seats")
    model.will(
        uses(
            ("add_ticket_comment", {"ticket_id": ticket.id, "comment": "Solved."}),
            ("update_ticket_status", {"ticket_id": ticket.id, "status": "Cancelled"}),
        )
    )

    answer = chat.send("Write 'Solved.' on my ticket and cancel it")

    assert "one change at a time" in answer["text"]
    assert db_session.query(AssistantAction).count() == 1
    chat.send("yes")
    db_session.refresh(ticket)
    assert (len(ticket.comments), ticket.status) == (1, "Open")


# --- The ticket system has problems ------------------------------------------


def set_timeout(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    original = TicketTools.__init__

    def impatient(self: TicketTools, url: str, token: str) -> None:
        original(self, url, token, timeout_seconds=seconds)

    monkeypatch.setattr(TicketTools, "__init__", impatient)


def test_timeout_after_saving_is_checked_and_not_repeated(
    chat: Chat,
    model: ScriptedModel,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = propose_ticket(chat, model)
    create = TicketService.create

    def slow_create(self: TicketService, data: Any) -> Ticket:
        ticket = create(self, data)
        time.sleep(1)
        return ticket

    monkeypatch.setattr(TicketService, "create", slow_create)
    set_timeout(monkeypatch, 0.5)

    result = chat.decide(action, "confirm")

    ticket = db_session.query(Ticket).one()
    assert "I checked: it worked" in result["text"]
    assert f"#{ticket.id}" in result["text"]


def test_crash_after_saving_is_checked_too(
    chat: Chat,
    model: ScriptedModel,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = propose_ticket(chat, model)

    def explode(*_args: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(_Services, "details", explode)

    assert "I checked: it worked" in chat.decide(action, "confirm")["text"]
    assert db_session.query(Ticket).count() == 1


def test_crash_before_saving_is_not_reported_as_done(
    chat: Chat,
    model: ScriptedModel,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = propose_ticket(chat, model)

    def explode(*_args: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(TicketService, "create", explode)

    result = chat.decide(action, "confirm")

    assert "did not confirm this" in result["text"]
    assert db_session.query(AssistantAction).one().status == "unknown"


# --- The model has problems --------------------------------------------------


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (LanguageModelError("HTTP 500"), "I can't answer right now"),
        (LanguageModelError("HTTP 429", limit_reached=True), "again in a minute"),
        (
            LanguageModelError("HTTP 429", limit_reached=True, wait_seconds=47),
            "again in 47 seconds",
        ),
        (
            LanguageModelError("HTTP 429", limit_reached=True, wait_seconds=36000),
            "again later",
        ),
    ],
)
def test_unavailable_model_gives_a_clear_answer(
    chat: Chat, model: ScriptedModel, error: LanguageModelError, expected: str
) -> None:
    model.will(error)

    answer = chat.send("Hello")

    assert expected in answer["text"]
    assert answer["trace"][-1]["kind"] == "error"
    url = f"/api/v1/assistant/conversations/{chat.conversation_id}"
    assert len(chat.client.get(url).json()["messages"]) == 2


def test_confirming_works_without_the_model(
    chat: Chat, model: ScriptedModel, db_session: Session
) -> None:
    propose_ticket(chat, model)

    # No reply is prepared: asking the model would fail the test.
    assert "I created ticket" in chat.send("yes")["text"]
    assert db_session.query(Ticket).count() == 1


def test_false_success_never_reaches_the_user(
    chat: Chat, model: ScriptedModel, db_session: Session
) -> None:
    lie = says("Good news, I have created the ticket for you!")
    model.will(lie, says("Shall we collect the details first?"))
    assert "collect the details" in chat.send("Create a ticket")["text"]

    model.will(lie, lie)
    answer = chat.send("Create a ticket")
    assert answer["text"].startswith("Nothing new was created, changed or sent")
    assert "did not help" in answer["trace"][-1]["text"]
    assert db_session.query(Ticket).count() == 0


def test_report_that_may_be_true_is_kept_and_completed(
    chat: Chat, model: ScriptedModel, db_session: Session, dave: User
) -> None:
    ticket = add_ticket(db_session, dave, "Three more seats")
    report = says("Your comment has been added.")
    model.will(uses(("get_ticket_details", {"ticket_id": ticket.id})), report, report)

    answer = chat.send("Is there any news about my seats?")

    assert answer["text"].startswith(
        "Your comment has been added.\n\nNothing new was created, changed or sent"
    )


def test_only_a_confirmed_change_can_be_reported_later(
    assistant_app: FastAPI, chat: Chat, model: ScriptedModel, dave: User, erin: User
) -> None:
    def is_shown(chat: Chat) -> bool:
        model.will(*[says("I created the ticket for you.")] * 2)
        return "I created the ticket" in chat.send("Did you create it?")["text"]

    propose_ticket(chat, model)
    chat.send("no thanks")
    assert not is_shown(chat)

    chat.decide(propose_ticket(chat, model), "confirm")
    assert is_shown(chat)
    # The assistant remembers it in Dave's next conversation, but not in Erin's.
    assert is_shown(Chat(assistant_app, dave))
    assert not is_shown(Chat(assistant_app, erin))


def test_text_of_a_ticket_is_not_taken_for_a_claim(
    chat: Chat, model: ScriptedModel, db_session: Session, dave: User, erin: User
) -> None:
    title = "Ticket was closed without a reason"
    description = "I cancelled my annual plan. Why was the ticket closed?"
    comment = "I have added the three seats."
    ticket = add_ticket(db_session, dave, title, description=description)
    db_session.add(Comment(ticket_id=ticket.id, message=comment, created_by=erin.id))
    db_session.commit()
    text = f"#{ticket.id} {title} (Open)\n{description}\nNews - {comment}"

    # The model is not asked for a correction, which would need another reply.
    model.will(uses(("get_ticket_details", {"ticket_id": ticket.id})), says(text))

    assert chat.send("Show me my ticket")["text"] == text


def test_good_answer_is_kept_when_its_correction_fails(
    chat: Chat, model: ScriptedModel
) -> None:
    question = "What is the response target for P1?"
    without_source = says("P1 takes 30 minutes.")
    limit = LanguageModelError("too many requests", limit_reached=True)

    model.will(search(question), without_source, limit)
    assert chat.send(question)["text"] == "P1 takes 30 minutes."

    # A copied number must not point to a passage that is only found afterwards.
    model.will(says("P1 takes 30 minutes [1]."), search(question), limit)
    answer = chat.send(question)
    assert (answer["text"], answer["sources"]) == ("P1 takes 30 minutes.", [])

    # The same when it was the last allowed step.
    model.will(*[search(question)] * 5, without_source)
    assert chat.send(question)["text"] == "P1 takes 30 minutes."

    # The same when the correction is worse.
    for worse in ("I have created a ticket.", "Your ticket has been created."):
        model.will(search(question), without_source, says(worse))
        assert chat.send(question)["text"] == "P1 takes 30 minutes."

    # A false claim is not a good answer.
    model.will(says("I have created the ticket."), limit)
    assert "usage limit" in chat.send("Create a ticket")["text"]


def test_follow_up_question_gets_its_own_source(
    chat: Chat, model: ScriptedModel
) -> None:
    model.will(search("Response target for P1"), says("P1 takes 30 minutes [1]."))
    chat.send("What is the response target for P1?")

    # First the model answers from the conversation and copies the number.
    copied = says("P2 takes 2 business hours [1].")
    model.will(copied, search("Response target for P2"), copied)
    answer = chat.send("And for P2?")

    assert [s["document"] for s in answer["sources"]] == ["02_priority_and_sla.md"]


def test_source_number_never_stands_alone(chat: Chat, model: ScriptedModel) -> None:
    model.will(says("It takes 30 minutes [1]."), says("It takes 30 minutes [1]."))
    answer = chat.send("What is the response target for P1?")

    assert (answer["text"], answer["sources"]) == ("It takes 30 minutes.", [])


def test_brackets_in_a_ticket_title_are_kept(
    chat: Chat, model: ScriptedModel, db_session: Session, dave: User
) -> None:
    ticket = add_ticket(db_session, dave, "Footnote [1] is missing")
    comment = {"ticket_id": ticket.id, "comment": "Still missing"}
    model.will(search("How do I comment?"), uses(("add_ticket_comment", comment)))
    question = chat.send("Add to my footnote ticket: Still missing")
    done = chat.decide(question["action"], "confirm")

    assert "“Footnote [1] is missing”" in question["text"]
    assert question["sources"] == []
    assert "“Footnote [1] is missing”" in done["text"]


def test_model_that_never_stops_is_stopped(chat: Chat, model: ScriptedModel) -> None:
    model.will(*[uses(("search_tickets", {"query": "x"}))] * 6)

    assert "more specific" in chat.send("Loop")["text"]
    assert len(model.requests) == 6


def test_broken_knowledge_base_is_admitted(
    chat: Chat, model: ScriptedModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise KnowledgeBaseError("index is damaged")

    monkeypatch.setattr(KnowledgeBase, "search", broken)
    model.will(search("What is P1?"), says("I can't search the documents now."))

    answer = chat.send("What is P1?")

    assert "cannot be searched right now" in model.last_results[0]["error"]
    assert answer["trace"][0]["kind"] == "error"


# --- Memory ------------------------------------------------------------------


def test_long_conversation_is_summarized(
    chat: Chat, model: ScriptedModel, db_session: Session
) -> None:
    for number in range(9):
        model.will(says(f"Answer {number}"))
        chat.send(f"Question {number}")
    model.will(says("Answer 9"), says("The user asked questions 0 to 4."))
    chat.send("Question 9")
    model.will(says("Answer 10"))
    chat.send("Question 10")

    request = model.requests[-1]
    assert "The user asked questions 0 to 4." in request.instructions
    # The older half is only in the summary now, the rest is sent word for word.
    assert "Question 4" not in str(request.steps)
    assert "Question 5" in str(request.steps)
    assert len(request.steps) == 11


def test_failed_summary_loses_nothing(
    chat: Chat, model: ScriptedModel, db_session: Session, dave: User
) -> None:
    conversation = Conversation(user_id=dave.id, title="Long")
    db_session.add(conversation)
    db_session.flush()
    db_session.add_all(
        Message(
            conversation_id=conversation.id,
            role="assistant" if number % 2 else "user",
            text=f"Message {number}",
            details={},
        )
        for number in range(18)
    )
    db_session.commit()
    chat.conversation_id = conversation.id
    model.will(says("Answer"), LanguageModelError("busy"))

    assert chat.send("One more")["text"] == "Answer"

    model.will(says("Answer"), LanguageModelError("busy"))
    chat.send("And another")
    assert "Message 2" in str(model.requests[-2].steps)


# --- API ---------------------------------------------------------------------


def test_conversation_can_be_read_again(chat: Chat, model: ScriptedModel) -> None:
    propose_ticket(chat, model)
    chat.send("yes")

    listed = chat.client.get("/api/v1/assistant/conversations").json()
    assert [c["title"] for c in listed] == ["Login fails with error 500"]
    url = f"/api/v1/assistant/conversations/{chat.conversation_id}"
    messages = chat.client.get(url).json()["messages"]

    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert messages[1]["action"]["status"] == "done"
    assert messages[3]["action"] is None
    assert messages[0]["created_at"].endswith("Z")


@pytest.mark.parametrize("text", ["", "   ", "x" * 4001])
def test_empty_and_oversized_messages_are_rejected(chat: Chat, text: str) -> None:
    response = chat.client.post("/api/v1/assistant/messages", json={"text": text})

    assert response.status_code == 422


def test_numbers_that_do_not_fit_into_the_database_are_rejected(chat: Chat) -> None:
    number, url = 10**20, "/api/v1/assistant"
    confirm = {"decision": "confirm"}

    responses = [
        chat.client.get(f"{url}/conversations/{number}"),
        chat.client.post(f"{url}/actions/{number}/decision", json=confirm),
        chat.client.post(
            f"{url}/messages", json={"text": "hello", "conversation_id": number}
        ),
        chat.client.post(
            f"{url}/actions/1/decision",
            json={"decision": "add_to_existing", "ticket_id": number},
        ),
    ]

    assert [response.status_code for response in responses] == [422] * 4


def test_status_page_shows_which_part_is_broken(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    status = chat.client.get("/api/v1/assistant/status").json()
    assert [status[key]["ok"] for key in status] == [True, True, True]
    assert status["knowledge_base"]["detail"] == "24 passages"

    monkeypatch.setenv("MCP_SERVER_URL", "http://127.0.0.1:9/mcp")
    get_settings.cache_clear()
    status = chat.client.get("/api/v1/assistant/status").json()
    assert [status[key]["ok"] for key in status] == [True, True, False]
