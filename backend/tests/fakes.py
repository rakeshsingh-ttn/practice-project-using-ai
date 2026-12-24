"""Stand-ins for the AI parts, so tests are fast and give the same result always."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.assistant.llm import (
    ModelReply,
    Step,
    ToolCall,
    ToolDefinition,
    assistant_said,
)
from app.utils.text import keywords

DIMENSIONS = 256


def embed_words(texts: list[str]) -> list[list[float]]:
    """Embed by counting words: texts are similar when they share words.

    The real model is replaced so that tests need no download. It is measured
    separately, with scripts/evaluate_retrieval.py.
    """
    vectors = []
    for text in texts:
        vector = [0.0] * DIMENSIONS
        for word in keywords(text):
            digest = hashlib.sha256(word.encode()).digest()
            vector[int.from_bytes(digest[:4]) % DIMENSIONS] += 1.0
        length = math.sqrt(sum(value * value for value in vector)) or 1.0
        vectors.append([value / length for value in vector])
    return vectors


@dataclass(frozen=True)
class ModelRequest:
    """What the workflow sent to the language model."""

    instructions: str
    steps: list[Step]
    tools: list[str]

    def __str__(self) -> str:
        return json.dumps([self.instructions, self.steps], ensure_ascii=False)


Reply = ModelReply | Exception | Callable[["ScriptedModel"], ModelReply]


class ScriptedModel:
    """Plays the language model: gives prepared replies and records the requests.

    The tests check everything around the model. How well the real model chooses is
    measured separately, with scripts/evaluate_assistant.py.
    """

    name = "scripted"

    def __init__(self) -> None:
        self.replies: list[Reply] = []
        self.requests: list[ModelRequest] = []

    def will(self, *replies: Reply) -> None:
        """Set the replies for the next message."""
        assert not self.replies, f"replies were not used: {self.replies}"
        self.replies = list(replies)

    def reply(
        self, instructions: str, steps: list[Step], tools: list[ToolDefinition]
    ) -> ModelReply:
        """Return the next prepared reply."""
        names = [tool.name for tool in tools]
        self.requests.append(ModelRequest(instructions, list(steps), names))
        assert self.replies, "the model was asked more often than expected"
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, ModelReply) else reply(self)

    @property
    def last_results(self) -> list[dict[str, Any]]:
        """The tool results in the latest request, decoded."""
        steps = self.requests[-1].steps
        return [
            json.loads(step["result"])
            for step in steps
            if step["type"] == "function_result"
        ]


def says(text: str) -> ModelReply:
    """The model answers with a text."""
    return ModelReply(text, [], [assistant_said(text)])


def quotes(text: str, fact: str) -> Reply:
    """The model answers and cites the passage that contains the fact."""

    def reply(model: ScriptedModel) -> ModelReply:
        passages = next(
            result["passages"]
            for result in reversed(model.last_results)
            if "passages" in result
        )
        number = next(p["number"] for p in passages if fact in p["text"])
        return says(f"{text} [{number}].")

    return reply


def uses(*calls: tuple[str, dict[str, Any]]) -> ModelReply:
    """The model asks for one or more tools."""
    tool_calls = [
        ToolCall(f"call-{number}", name, arguments)
        for number, (name, arguments) in enumerate(calls)
    ]
    steps: list[Step] = [
        {"type": "function_call", "id": c.id, "name": c.name, "arguments": c.arguments}
        for c in tool_calls
    ]
    return ModelReply("", tool_calls, steps)
