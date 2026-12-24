"""Measure how well the knowledge base finds the passage that has the answer.

Usage (from backend/):
    uv run python ../scripts/evaluate_retrieval.py              # all test questions
    uv run python ../scripts/evaluate_retrieval.py "a question" # show what is found

It needs no API key: the search runs on this computer.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

from app.assistant.knowledge import RESULTS, KnowledgeBase, SearchResult  # noqa: E402

DOCUMENTS = BACKEND_ROOT.parent / "data" / "support_assistant_rag_knowledge_base"

LIFECYCLE = "01_ticket_lifecycle.md"
SLA = "02_priority_and_sla.md"
ROLES = "03_roles_and_access.md"
COMMENTS = "04_comments_and_handover.md"
TRIAGE = "05_ticket_creation_and_triage.md"
TROUBLE = "06_troubleshooting.md"
FAQ = "07_faq.md"
BOUNDARIES = "08_assistant_boundaries.md"
PRODUCTS = "09_fictional_products.md"

RETURNS = "What if the issue returns"

# Question -> where the answer is: the document, and words that only that passage has.
# Another passage of the same document does not count, because it does not help.
ANSWERABLE: dict[str, dict[str, str]] = {
    # From 10_rag_evaluation_questions.md
    "What is the difference between Resolved and Closed?": {
        LIFECYCLE: "a proposed solution has been provided"
    },
    "What is the illustrative P1 response target?": {SLA: "30 minutes"},
    "Can a requester view another user's private ticket by guessing its ID?": {
        ROLES: "Never reveal another user's private ticket"
    },
    "What information should a bug ticket include?": {
        TRIAGE: "A useful ticket includes",
        FAQ: "How do I create a ticket",
    },
    "What should happen before creating a possible duplicate?": {
        TRIAGE: "Before creating a possible duplicate"
    },
    "What is the difference between a public comment and an internal note?": {
        COMMENTS: "A public comment is visible"
    },
    "What should the assistant do if a tool times out?": {
        TROUBLE: "AI/tool failure",
        BOUNDARIES: "timed-out mutation",
    },
    "Which fictional plan includes advanced access controls?": {
        PRODUCTS: "TaskFlow Enterprise"
    },
    # Demo scenarios
    "What is your ticket resolution or SLA policy?": {SLA: "30 minutes"},
    "My issue is affecting all users. What priority should I select?": {
        SLA: "widespread impact"
    },
    # The same topics in a customer's own words
    "how fast do you reply when everything is down": {SLA: "30 minutes"},
    "I can't sign in, what do you need from me?": {TROUBLE: "**Login:**"},
    "why can't I see my ticket": {TROUBLE: "**Ticket not visible:**"},
    "can another customer read my ticket": {
        ROLES: "Never reveal another user's private ticket"
    },
    "my file upload keeps failing": {TROUBLE: "**Attachment failure:**"},
    "the app is really slow today": {TROUBLE: "**Slow application:**"},
    "the problem came back after you fixed it": {FAQ: RETURNS, LIFECYCLE: "Reopened"},
    "am I allowed to change the priority myself": {
        FAQ: "Can I change priority",
        SLA: "A requested priority is context",
    },
    "does the basic plan have reporting": {PRODUCTS: "TaskFlow Basic"},
    "who can reassign a ticket to someone else": {ROLES: "Team Lead"},
    "what does pending customer mean": {LIFECYCLE: "Pending Customer: waiting"},
    "what should I do if my issue happens again after it was resolved": {
        FAQ: RETURNS,
        LIFECYCLE: "Reopen the existing ticket",
    },
    "what details do you need to raise a bug": {
        TRIAGE: "A useful ticket includes",
        FAQ: "How do I create a ticket",
    },
    "who can see internal notes": {COMMENTS: "restricted to authorized internal"},
    "my update is being rejected": {TROUBLE: "**Cannot update:**"},
    "what is the response time for a small question": {SLA: "2 business days"},
    "what does an administrator do": {ROLES: "Administrator: manages"},
    "will you ask me for my password": {TROUBLE: "never ask for passwords"},
    "which plan has team queues": {PRODUCTS: "TaskFlow Team"},
    "should I open a new ticket or use the old one": {
        LIFECYCLE: "create a new one",
        FAQ: RETURNS,
        TRIAGE: "add information to the existing ticket",
    },
    "a colleague takes over my ticket tomorrow, what should I write": {
        COMMENTS: "For multi-day handover"
    },
}

# The same, with the word "ticket", which is in most passages.
ANSWERABLE |= {
    "How do I create a ticket?": {
        FAQ: "How do I create a ticket",
        TRIAGE: "A useful ticket includes",
    },
    "How do I find a ticket?": {FAQ: "How do I find a ticket"},
    "How can I search for my tickets?": {FAQ: "How do I find a ticket"},
    "Can AI change the status of my ticket?": {FAQ: "Can AI change status"},
    "Can I change the priority of my ticket?": {
        FAQ: "Can I change priority",
        SLA: "A requested priority is context",
    },
    "What happens when a ticket is resolved?": {
        LIFECYCLE: "a proposed solution has been provided"
    },
    "What does it mean when a ticket is closed?": {
        LIFECYCLE: "a proposed solution has been provided"
    },
    "Who can assign tickets?": {ROLES: "Team Lead"},
    "Who can see my ticket?": {ROLES: "permitted to access"},
    "What should a good ticket contain?": {
        TRIAGE: "A useful ticket includes",
        FAQ: "How do I create a ticket",
    },
    "What is the lifecycle of a ticket?": {LIFECYCLE: "Typical flow"},
    "I cannot update my ticket": {TROUBLE: "**Cannot update:**"},
    "My ticket is not visible": {TROUBLE: "**Ticket not visible:**"},
    "Can I reopen a ticket?": {LIFECYCLE: "Reopen the existing ticket", FAQ: RETURNS},
    "What statuses can a ticket have?": {LIFECYCLE: "Open: newly created"},
    "How do I add a comment to a ticket?": {COMMENTS: "A public comment is visible"},
    "What should I do if I already have a ticket for the same problem?": {
        TRIAGE: "Before creating a possible duplicate",
        FAQ: RETURNS,
        LIFECYCLE: "Reopen the existing ticket",
    },
    "What does triage of a ticket mean?": {TRIAGE: "Triage: clarify the issue"},
}
ANSWERABLE |= {
    question: {SLA: "30 minutes"}
    for question in (
        "What is the response target for tickets?",
        "What are the response targets for tickets?",
        "response time for medium priority tickets",
        "What is the response target for a medium priority ticket?",
        "How long does it take to respond to a ticket?",
        "What is the SLA for tickets?",
        "ticket SLA policy",
        "What is the response target policy?",
        "What is the response time for each priority level?",
        "What is the initial response time for support tickets?",
        "How quickly will support respond to my ticket?",
        "What are the ticket priorities and their response times?",
        "Which response target applies to a medium priority ticket?",
        "What is the resolution time for tickets?",
        "How long until someone looks at my ticket?",
        "When will I get an answer to my ticket?",
    )
}

# Nothing in the documents answers these.
NOT_COVERED = [
    "What is the refund policy for a real retailer?",
    "What are your office hours?",
    "How much does the Enterprise plan cost?",
    "Do you offer a student discount?",
    "What is the weather in Paris tomorrow?",
    "Who won the football world cup?",
    "How do I bake sourdough bread?",
    "Can you recommend a good laptop?",
    "What is your phone number?",
    "Write me a poem about the sea",
    "What is your refund policy?",
    "Can I pay by credit card?",
    "How do I delete my account?",
    "Is there a mobile app?",
    "What is the administrator password?",
]


def show(base: KnowledgeBase, question: str) -> None:
    results = base.search(question)
    if not results:
        print("Nothing relevant: the assistant will say it does not know.")
    for number, result in enumerate(results, start=1):
        print(f"\n{number}. {result.source}  (similarity {result.similarity})")
        print(result.text)


def has_answer(result: SearchResult, places: dict[str, str]) -> bool:
    return result.source in places and places[result.source] in result.text


def evaluate(base: KnowledgeBase) -> None:
    first = found = 0
    for question, places in ANSWERABLE.items():
        results = base.search(question)
        right = [has_answer(result, places) for result in results]
        first += right[:1] == [True]
        found += any(right)
        if not any(right):
            print(f"MISSED: {question} (expected in {', '.join(places)})")
    total = len(ANSWERABLE)
    print(f"Right passage first:       {first}/{total}")
    print(f"Right passage in top {RESULTS}:    {found}/{total}")

    empty = [q for q in NOT_COVERED if not base.search(q)]
    print(f"Unrelated question, nothing found: {len(empty)}/{len(NOT_COVERED)}")
    print("Related passages found, but no answer in them. The language model must")
    print("notice this and say so:")
    for question in NOT_COVERED:
        if question not in empty:
            print(f"  - {question}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        knowledge_base = KnowledgeBase(DOCUMENTS, Path(folder))
        if len(sys.argv) > 1:
            show(knowledge_base, " ".join(sys.argv[1:]))
        else:
            print(f"{knowledge_base.passage_count()} passages indexed\n")
            evaluate(knowledge_base)
