"""Splitting documents into passages."""

from __future__ import annotations

from app.assistant.chunking import split_markdown


def test_each_section_becomes_a_passage_with_its_heading() -> None:
    passages = split_markdown("# Guide\nIntro.\n\n## Login\nReset it.\n\n## Empty\n")

    assert [(p.heading, p.text) for p in passages] == [
        ("Guide", "Intro."),
        ("Login", "Reset it."),
    ]


def test_long_section_is_split_between_paragraphs() -> None:
    paragraphs = [f"Paragraph {n}. " + "word " * 20 for n in range(6)]
    passages = split_markdown("# Guide\n" + "\n\n".join(paragraphs), max_chars=300)

    assert len(passages) > 1
    assert all(p.heading == "Guide" for p in passages)
    assert all(len(p.text) <= 300 for p in passages)
    assert "\n".join(p.text for p in passages) == "\n".join(paragraphs)


def test_table_is_never_cut() -> None:
    rows = "\n".join(f"| P{n} | {'long text ' * 10}|" for n in range(8))
    table = f"| Priority | Target |\n|---|---|\n{rows}"

    passages = split_markdown(f"# SLA\nBefore.\n\n{table}\n\nAfter.", max_chars=100)

    assert table in [p.text for p in passages]


def test_each_faq_entry_is_its_own_passage() -> None:
    passages = split_markdown("# FAQ\n**One?** Yes.\n\n**Two?** No.\n")

    assert [p.text for p in passages] == ["**One?** Yes.", "**Two?** No."]
