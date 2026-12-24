"""Splits Markdown documents into passages for the knowledge base."""

from __future__ import annotations

import re
from dataclasses import dataclass

# About 100 words, well within the embedding model's limit of 256 tokens. Every size
# from 200 to 1,500 characters found the answer to the same number of test questions.
MAX_PASSAGE_CHARS = 600

_HEADING = re.compile(r"^#{1,6}\s+(?P<title>.+?)\s*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")


@dataclass(frozen=True)
class Passage:
    """One piece of a document, together with the heading above it."""

    heading: str
    text: str


def split_markdown(
    markdown: str,
    max_chars: int = MAX_PASSAGE_CHARS,
) -> list[Passage]:
    """Split by headings, then by size, without cutting a table or list in half."""
    passages: list[Passage] = []
    heading = ""
    lines: list[str] = []
    for line in markdown.splitlines():
        match = _HEADING.match(line)
        if match is None:
            lines.append(line)
            continue
        passages += _split_section(heading, lines, max_chars)
        heading, lines = match["title"], []
    return passages + _split_section(heading, lines, max_chars)


def _split_section(heading: str, lines: list[str], max_chars: int) -> list[Passage]:
    texts: list[str] = []
    for block in _group_blocks(lines):
        # A bold start such as "**Login:** ..." is a topic of its own.
        starts_topic = block.startswith("**")
        fits = bool(texts) and len(texts[-1]) + len(block) < max_chars
        if fits and not starts_topic:
            texts[-1] = f"{texts[-1]}\n{block}"
        else:
            texts.append(block)
    return [Passage(heading=heading, text=text) for text in texts]


def _group_blocks(lines: list[str]) -> list[str]:
    """Join the rows of a table, and the items of a list, into one block."""
    blocks: list[str] = []
    previous = ""
    for line in lines:
        kind = _line_kind(line)
        if kind in {"table", "list"} and kind == previous:
            blocks[-1] = f"{blocks[-1]}\n{line}"
        elif kind != "blank":
            blocks.append(line)
        previous = kind
    return blocks


def _line_kind(line: str) -> str:
    if not line.strip():
        return "blank"
    if line.lstrip().startswith("|"):
        return "table"
    return "list" if _LIST_ITEM.match(line) else "text"
