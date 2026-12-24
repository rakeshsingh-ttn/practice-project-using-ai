"""Searching the knowledge base, with a simple embedder instead of the real model."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.assistant.knowledge import KnowledgeBase, KnowledgeBaseError
from tests.fakes import embed_words

PACK = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "support_assistant_rag_knowledge_base"
)


@pytest.fixture
def documents(tmp_path: Path) -> Path:
    folder = tmp_path / "documents"
    folder.mkdir()
    (folder / "refunds.md").write_text("# Refunds\nRefunds take five days.")
    (folder / "login.md").write_text("# Login\nReset your password on the login page.")
    (folder / "README.md").write_text("# Notes\nRefunds notes for developers.")
    return folder


def open_base(documents: Path) -> KnowledgeBase:
    return KnowledgeBase(documents, documents.parent / "index", embed=embed_words)


def test_search_returns_the_matching_passage_and_its_source(documents: Path) -> None:
    results = open_base(documents).search("How long do refunds take?")

    assert results[0].source == "refunds.md"
    assert results[0].heading == "Refunds"
    assert "five days" in results[0].text


def test_passage_without_a_shared_word_is_found_by_its_meaning(documents: Path) -> None:
    def embed_topic(texts: list[str]) -> list[list[float]]:
        is_money = [("money" in text or "Refunds" in text) for text in texts]
        return [[1.0, 0.0] if money else [0.0, 1.0] for money in is_money]

    base = KnowledgeBase(documents, documents.parent / "index", embed=embed_topic)

    assert base.search("Where is my money?")[0].source == "refunds.md"


def test_exact_word_is_found_even_if_all_meanings_look_the_same(
    documents: Path,
) -> None:
    def embed_nothing(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    base = KnowledgeBase(documents, documents.parent / "index", embed=embed_nothing)

    assert base.search("refunds")[0].source == "refunds.md"
    assert base.search("login")[0].source == "login.md"


def test_word_ticket_does_not_decide_what_is_found(documents: Path) -> None:
    (documents / "faq.md").write_text("# Tickets\nTickets")
    (documents / "times.md").write_text(
        "# Times\nThe target is 30 minutes for outages, and a week for small questions."
    )

    base = open_base(documents)

    assert base.search("What is the target for tickets?")[0].source == "times.md"
    # It only shows that the question belongs here, even if no other word matches.
    assert base.search("Who won the cup?") == []
    assert base.search("Who won the ticket?") != []


def test_off_topic_question_finds_nothing(documents: Path) -> None:
    assert open_base(documents).search("Who won the football cup?") == []
    assert open_base(documents).search("") == []


def test_developer_notes_and_test_questions_are_not_indexed(documents: Path) -> None:
    (documents / "10_rag_evaluation_questions.md").write_text("# Q\nHow long, refunds?")

    base = open_base(documents)

    assert base.passage_count() == 2
    assert {r.source for r in base.search("refunds login")} == {
        "refunds.md",
        "login.md",
    }


def test_changed_document_is_indexed_again(documents: Path) -> None:
    assert "five days" in open_base(documents).search("refunds")[0].text
    (documents / "refunds.md").write_text("# Refunds\nRefunds take two weeks.")

    results = open_base(documents).search("refunds")

    assert "two weeks" in results[0].text
    assert not [r for r in results if "five days" in r.text]


def test_document_changed_while_running_is_used_at_once(documents: Path) -> None:
    base = open_base(documents)
    assert "five days" in base.search("refunds")[0].text
    (documents / "refunds.md").write_text("# Refunds\nRefunds take two weeks.")

    assert "two weeks" in base.search("refunds")[0].text


def test_search_works_again_after_a_failed_start(documents: Path) -> None:
    attempts = 0

    def embed_later(texts: list[str]) -> list[list[float]]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("the embedding model could not be downloaded")
        # The second time, the passages cannot be stored.
        return [] if attempts == 2 else embed_words(texts)

    base = KnowledgeBase(documents, documents.parent / "index", embed=embed_later)
    for _ in range(2):
        with pytest.raises(KnowledgeBaseError):
            base.search("refunds")

    assert base.search("refunds")[0].source == "refunds.md"
    assert open_base(documents).search("refunds")[0].source == "refunds.md"


def test_unchanged_documents_are_not_embedded_again(documents: Path) -> None:
    open_base(documents).search("refunds")
    embedded: list[str] = []

    def recording_embedder(texts: list[str]) -> list[list[float]]:
        embedded.extend(texts)
        return embed_words(texts)

    base = KnowledgeBase(
        documents, documents.parent / "index", embed=recording_embedder
    )
    base.search("login")

    assert embedded == ["login"]


def test_search_syntax_in_a_question_is_harmless(documents: Path) -> None:
    results = open_base(documents).search('refunds" OR * NEAR(( ; DROP TABLE passages')

    assert results[0].source == "refunds.md"


def test_missing_documents_raise_a_clear_error(tmp_path: Path) -> None:
    base = KnowledgeBase(tmp_path / "nowhere", tmp_path / "index", embed=embed_words)

    with pytest.raises(KnowledgeBaseError, match="No documents found"):
        base.search("refunds")


def test_failure_is_not_reported_as_nothing_found(documents: Path) -> None:
    def broken(_texts: list[str]) -> list[list[float]]:
        raise RuntimeError("model file is missing")

    base = KnowledgeBase(documents, documents.parent / "index", embed=broken)

    with pytest.raises(KnowledgeBaseError):
        base.search("refunds")


@pytest.mark.parametrize(
    ("question", "source"),
    [
        ("What is the P1 response target?", "02_priority_and_sla.md"),
        ("What does Resolved mean?", "01_ticket_lifecycle.md"),
        ("Which plan includes advanced access controls?", "09_fictional_products.md"),
    ],
)
def test_supplied_documents_answer_exact_terms(
    tmp_path: Path, question: str, source: str
) -> None:
    results = KnowledgeBase(PACK, tmp_path, embed=embed_words).search(question)

    assert source in [result.source for result in results]
