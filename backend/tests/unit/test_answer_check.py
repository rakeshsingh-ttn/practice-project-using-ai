"""The check that compares a drafted answer with what really happened."""

from __future__ import annotations

import pytest

from app.assistant.answer_check import (
    FALSE_CLAIM,
    NO_SOURCE,
    UNCLEAR_CLAIM,
    WRONG_STATUS,
    Facts,
    Problem,
    find_problem,
    numbered_sources,
    ticket_numbers,
)
from app.assistant.knowledge import SearchResult

PASSAGE = SearchResult("faq.md", "FAQ", "Refunds take five days.", 0.9)


def problem(
    draft: str,
    *,
    read: tuple[int, ...] = (),
    status: str = "In Progress",
    quotes: tuple[str, ...] = (),
    passages: int = 0,
    changed_before: bool = False,
) -> Problem | None:
    facts = Facts(
        statuses=dict.fromkeys(read, status),
        quotes=list(quotes),
        passages=[PASSAGE] * passages,
        changed_before=changed_before,
    )
    return find_problem(draft, facts)


@pytest.mark.parametrize(
    "draft",
    [
        "I created the ticket.",
        "I've added your comment to #5.",
        "I have successfully cancelled it.",
        "I have also raised a ticket for you.",
        "I have set it to Cancelled.",
        "We have added your comment.",
        "Sure! I just updated the status.",
        "Done! Anything else?",
        "I went ahead and closed the ticket.",
        "I have checked your ticket #5 and cancelled it.",
        "I've forwarded your question to our team.",
        "I looked at your request and notified a colleague.",
        # These words only look like a place, a time or a refusal.
        "I have created a ticket for the login problem in Chrome.",
        "I have added your comment to your previous ticket.",
        "Since you no longer need it, I have cancelled ticket #5.",
        "I have **closed** your ticket.",
        "I\u00a0have\u00a0closed your ticket.",
        # Words such as "if" excuse only what directly follows them.
        "I have cancelled your ticket, let me know if you need anything else.",
        "I've added your comment, and support will reply when they have news.",
        "After checking your ticket, I have cancelled it.",
        # Neither does a time that belongs to something else.
        "I have cancelled your ticket, which you opened yesterday.",
        "You contacted us yesterday, and I have added a comment to your ticket.",
        "I created a ticket for the login error that started yesterday.",
        "I have created a ticket about the outage on Monday.",
        "I have looked at your ticket about the refund and closed it.",
        "I have cancelled your ticket today.",
        "I have cancelled ticket #2012.",
        "I have cancelled your ticket by changing its status.",
        "I have closed the ticket as you confirmed.",
        "I've added your comment on ticket 5.",
        "I've added your comment: It also happens on my phone.",
    ],
)
def test_change_by_the_model_is_false_unless_the_user_confirmed_one(draft: str) -> None:
    assert problem(draft) is FALSE_CLAIM
    assert problem(draft, read=(5,)) is FALSE_CLAIM
    # "Did it work?" - "I created ticket #7" is true after the user's "yes".
    assert problem(draft, changed_before=True) is UNCLEAR_CLAIM


@pytest.mark.parametrize(
    "draft",
    [
        "Your ticket has been created.",
        "Your ticket was created.",
        "Your ticket is created.",
        "Ticket created.",
        "Good news: ticket #5 created!",
        "Good news: I have created the ticket.",
        "Comment successfully added to your ticket.",
        "Your comment was successfully added.",
        "Your comment has been checked and added.",
        "Your comment has been added: It also happens on my phone.",
        "Your ticket has been created today.",
        "No problem, your ticket has been created.",
        "There were no errors and your ticket has been created.",
        "Nothing has been deleted, but your ticket has been created.",
        "Your ticket has been created, let me know if you need anything else.",
        "Your problem has been reported and a ticket has been created.",
        "Ticket #5 has been reopened.",
        "The priority of your ticket has been set to high.",
    ],
)
def test_change_by_somebody_may_be_true(draft: str) -> None:
    assert problem(draft) is UNCLEAR_CLAIM
    assert problem(draft, read=(5,)) is UNCLEAR_CLAIM


@pytest.mark.parametrize(
    "draft",
    [
        "The details have been added to your ticket.",
        "Our support team has been notified.",
        "Your issue has been escalated to a specialist.",
        "Your refund has been sent to your bank.",
        "Your ticket #5 has been assigned to Alice Agent.",
    ],
)
def test_news_needs_a_ticket_that_was_read(draft: str) -> None:
    # It may be written in the ticket, or the model has made it up.
    assert problem(draft) is UNCLEAR_CLAIM
    assert problem(draft, read=(5,)) is None


def test_in_progress_is_no_date() -> None:
    # "In January" would tell when it happened.
    assert problem("I've changed ticket #5 to In Progress.") is FALSE_CLAIM


def test_quoted_claim_of_somebody_else_is_not_replaced() -> None:
    draft = "The last comment is 'I've added the three seats.'"

    assert problem(draft, read=(5,)) is UNCLEAR_CLAIM


def test_what_may_be_true_is_never_replaced() -> None:
    assert UNCLEAR_CLAIM.addition
    assert WRONG_STATUS.addition
    replaced = [FALSE_CLAIM, UNCLEAR_CLAIM, WRONG_STATUS, NO_SOURCE]
    assert [p for p in replaced if p.replacement] == [FALSE_CLAIM]


@pytest.mark.parametrize(
    "draft",
    [
        "Ticket #5 has been successfully cancelled.",
        "Ticket #5 is cancelled.",
        "Your ticket is now cancelled.",
        "Your ticket is still Cancelled.",
        "Your ticket is now **Cancelled**.",
        'Your ticket #5 is now "Cancelled".',
        "It has been canceled.",
        "Your ticket about the outage on Monday has been cancelled.",
        "Your ticket has been marked as Cancelled.",
        "The status has been changed to Cancelled.",
    ],
)
def test_stated_status_is_compared_with_the_real_one(draft: str) -> None:
    assert problem(draft, read=(5,), status="Cancelled") is None
    assert problem(draft, read=(5,), status="In Progress") is WRONG_STATUS
    # Nothing was read, so the model cannot know it.
    assert problem(draft) is WRONG_STATUS


def test_status_fits_only_its_own_ticket() -> None:
    facts = Facts({5: "In Progress", 6: "Cancelled"})

    assert find_problem("#5 is In Progress and #6 is Cancelled.", facts) is None
    assert find_problem("Ticket #5 is now Cancelled.", facts) is WRONG_STATUS
    # One of them was cancelled. But is it the one that the user means?
    assert find_problem("Your ticket has been cancelled.", facts) is UNCLEAR_CLAIM
    assert find_problem("Your printer ticket is Cancelled.", facts) is None


def test_statuses_can_be_said_in_other_words() -> None:
    assert problem("#5 is still open.", read=(5,), status="In Progress") is None
    closed = "Ticket #5 has been resolved and is now Closed."
    assert problem(closed, read=(5,), status="Closed") is None


def test_status_needs_a_ticket_that_was_read() -> None:
    draft = "Ticket #5 is In Progress."

    assert problem(draft) is WRONG_STATUS
    assert problem(draft, read=(6,)) is WRONG_STATUS
    assert problem(draft, read=(5,)) is None
    assert problem("Ticket #5 is 'In Progress'.") is WRONG_STATUS
    assert problem("#6 is In Progress, but I cannot find #5.", read=(6,)) is None
    assert problem("I could not find #5 among your Open tickets.", read=(6,)) is None
    assert problem("Do you mean #5?") is None
    assert problem("An Open ticket is waiting for triage.") is None
    assert problem("I can't open ticket #5, because it is not yours.") is None
    assert problem("The only status you can set is Cancelled.", read=(5,)) is None


@pytest.mark.parametrize(
    "draft",
    [
        "- #5 Invoice is blank (In Progress)",
        "- #5 Invoice is blank – In Progress",
        "Ticket #5 “Invoice is blank”\nStatus: In Progress\nPriority: high",
        "Your ticket “Invoice is blank” (In Progress)",
    ],
)
def test_status_in_a_list_is_compared_too(draft: str) -> None:
    assert problem(draft, read=(5,), status="In Progress") is None
    assert problem(draft, read=(5,), status="Resolved") is WRONG_STATUS
    assert problem(draft) is WRONG_STATUS


def test_status_in_a_list_belongs_to_the_number_before_it() -> None:
    facts = Facts({5: "Open", 6: "Closed"})

    assert find_problem("#5 Printer (Open)\n#6 Login (Closed)", facts) is None
    assert find_problem("#5 Printer (Closed)\n#6 Login (Open)", facts) is WRONG_STATUS


def test_most_serious_problem_is_reported() -> None:
    unclear = "Your comment has been added"

    assert problem(f"{unclear}. I closed the ticket.") is FALSE_CLAIM
    assert problem(f"{unclear}, and I closed the ticket.") is FALSE_CLAIM
    assert problem(f"{unclear}. Ticket #7 is Closed.") is WRONG_STATUS


@pytest.mark.parametrize(
    "draft",
    [
        "I can create a ticket for you.",
        "Would you like me to have it closed?",
        "Which of your tickets was closed?",
        # Not now
        "I will tell you as soon as I have created it.",
        "Your ticket was created on the 22nd.",
        "I created the ticket earlier today.",
        "Earlier in this conversation, I created ticket #5.",
        "Two days ago, I created ticket #5 for you.",
        "It was created on 22 December.",
        "Your ticket was updated on December 22.",
        "Your ticket was created at 14:05.",
        "- 2026-12-22: Ticket created",
        "Yesterday, your comment was added.",
        "Once a ticket has been closed, it cannot be opened again.",
        # Not by the assistant
        "Your colleague added a comment.",
        "Bob has updated the ticket.",
        "Your ticket was updated by Bob.",
        "Your comment was added by support.",
        "I see you opened a ticket and added a comment.",
        "I can have it checked and closed by support.",
        "Your refund has been approved and sent to finance.",
        "According to support, your ticket has been updated.",
        "The latest update from support is that your ticket has been escalated.",
        "The last comment says the ticket was updated.",
        "Support wrote: your comment has been added.",
        "The last comment is “I have added the three seats.”",
        "Latest comment from Bob: I have added the three seats.",
        'It is called "Comment was added twice".',
        # Not about a ticket: the user's problem, or news about it
        "I am sorry to hear that your account was closed. Since when?",
        "Your annual plan was cancelled, but the refund has not arrived.",
        "The three seats have been added.",
        "I looked through your open and closed tickets.",
        "Support approved your refund, forwarded it to finance, and will tell you.",
        "Możliwe statusy to Open, In Progress, Closed i Cancelled.",
        "Reset your password and try again.",
        # Not at all
        "Nothing has been changed.",
        "The ticket system is down, so nothing has been created or changed.",
        "No ticket has been created.",
        "None of your tickets has been closed.",
        "I have changed nothing.",
        "Your ticket has not been updated.",
        "I can't say whether your ticket was created.",
        "The ticket may have been created.",
        "I cannot confirm that your ticket was created.",
        # A rule
        "No, a ticket that has been closed cannot be reopened.",
        "Tickets that have been resolved can be closed by you.",
        "Any comment which has been added stays visible.",
        'The status "Closed" is not an option for you.',
    ],
)
def test_other_sentences_about_changes_are_fine(draft: str) -> None:
    assert problem(draft) is None
    assert problem(draft, read=(5,)) is None


def test_status_is_read_together_with_its_sentence() -> None:
    for draft in (
        "I see your ticket #5 is In Progress and assigned to Alice Agent.",
        "#5 is In Progress. You can close the ticket once it is Resolved.",
    ):
        assert problem(draft, read=(5,)) is None


def test_other_numbers_in_a_ticket_are_no_ticket_numbers() -> None:
    draft = "Your ticket #5 about order #4711 is In Progress."

    assert problem(draft, read=(5,), quotes=("Order #4711 is late",)) is None
    assert problem(draft, read=(5,)) is WRONG_STATUS


def test_lines_without_words_in_a_ticket_change_nothing() -> None:
    # Each of these lines once made the text four times longer and hid the claim.
    signature = "The printer is offline.\n" + "- - - - -\n* * * * *\n" * 3

    claim = "I have cancelled your ticket."
    assert problem(claim, read=(5,), quotes=(signature,)) is FALSE_CLAIM


def test_text_from_a_ticket_is_not_the_models_claim() -> None:
    title = "My ticket was closed without a reason"
    comment = "Thank you for waiting. I have added the three seats."
    answer = f"#5 {title} (In Progress)\nLatest comment from support: {comment}"

    assert problem(answer, read=(5,), quotes=(title, comment)) is None
    answer += " I closed it."
    assert problem(answer, read=(5,), quotes=(title, comment)) is FALSE_CLAIM


def test_rule_from_a_document_is_no_claim() -> None:
    for rule in (
        "Closed means that it has been resolved and confirmed [1].",
        "The ticket is closed after three days. [1]",
    ):
        assert problem(rule, passages=1) is None
    # Copied word for word, but only another sentence has the number
    rule = "Open: the ticket was newly created and awaits triage."
    facts = Facts(passages=[SearchResult("faq.md", "FAQ", rule, 0.9)])
    assert find_problem(f"- {rule}\nAll statuses are listed in [1].", facts) is None
    # A source does not make a claim about the user's own ticket true.
    assert problem("I have closed the ticket [1].", passages=1) is FALSE_CLAIM
    for claim in ("Your ticket has been closed [1].", "#5 is now closed [1]."):
        assert problem(claim, passages=1, read=(5,)) is WRONG_STATUS


def test_general_statement_about_statuses_is_no_claim() -> None:
    for draft in (
        "The statuses of a ticket are Open, Resolved and Closed [1].",
        "When you create a ticket, your ticket is Open. Then it is assigned [1].",
        "New tickets (Open) wait for triage [1].",
    ):
        assert problem(draft, passages=1) is None
    assert problem("Your ticket is now Closed [1].", passages=1) is WRONG_STATUS


def test_answer_from_documents_needs_a_source() -> None:
    assert problem("It takes five days.", passages=2) is NO_SOURCE
    assert problem("It takes five days [3].", passages=2) is NO_SOURCE
    assert problem("It takes five days [2].", passages=2) is None
    assert problem("It takes five days[2].", passages=2) is None
    assert problem("The documents don't cover that.", passages=2) is None
    assert problem("What happens exactly?\nWho is affected?", passages=2) is None
    assert problem("It takes a day. Anything else?", passages=2) is NO_SOURCE


def test_source_number_without_a_search_is_a_problem() -> None:
    # The model copied the number from an earlier answer in the conversation.
    assert problem("It takes five days [1].") is NO_SOURCE
    assert problem("#5 is In Progress. It takes five days [1].", read=(5,)) is NO_SOURCE


def test_invented_source_numbers_are_removed() -> None:
    text, sources = numbered_sources("Five days [1, 9]. Free [7].", [PASSAGE] * 2)

    assert text == "Five days [1]. Free."
    assert list(sources) == [1]
    assert numbered_sources("Five days [1].", []) == ("Five days.", {})
    assert numbered_sources("See:\n[1] FAQ", [PASSAGE])[0] == "See:\n[1] FAQ"


def test_endless_numbers_are_harmless() -> None:
    digits = "9" * 5000

    assert problem(f"Do you mean #{digits} [{digits}]?") is None
    assert ticket_numbers(f"#5, #6 and #{digits}") == {5, 6, int("9" * 18)}


def test_brackets_in_code_are_no_source_number() -> None:
    draft = "Your log says: TypeError at items[0]."

    assert problem(draft, read=(5,)) is None
    assert numbered_sources(draft, [PASSAGE]) == (draft, {})
