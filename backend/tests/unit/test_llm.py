"""The Gemini adapter, tested against a local server that plays the Gemini API."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from app.assistant.llm import (
    GeminiModel,
    LanguageModelError,
    MissingModel,
    ToolDefinition,
    tool_returned,
    user_said,
)

TOOL = ToolDefinition("search_tickets", "Find tickets", {"type": "object"})


class FakeGemini(ThreadingHTTPServer):
    """Returns one prepared response and records the requests."""

    status = 200
    # Statuses of the first responses, before the normal one.
    failures: list[int]
    retry_after = ""
    # Seconds that the first responses take. The normal ones are immediate.
    delays: list[float]
    steps: list[dict[str, Any]] = []
    message = ""
    requests: list[dict[str, Any]]


class _Handler(BaseHTTPRequestHandler):
    server: FakeGemini

    def log_message(self, *args: object) -> None:
        """Keep the test output clean."""

    def do_POST(self) -> None:
        length = int(self.headers["content-length"])
        self.server.requests.append(json.loads(self.rfile.read(length)))
        if self.server.delays:
            time.sleep(self.server.delays.pop(0))
        body: dict[str, Any] = {"error": {"message": self.server.message}}
        failures = self.server.failures
        status = failures.pop(0) if failures else self.server.status
        if status == 200:
            body = {
                "id": "1",
                "object": "interaction",
                "status": "completed",
                "model": "test-model",
                "created": "2026-01-01T00:00:00Z",
                "updated": "2026-01-01T00:00:00Z",
                "steps": self.server.steps,
            }
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        if self.server.retry_after:
            self.send_header("retry-after", self.server.retry_after)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def gemini() -> Generator[FakeGemini]:
    server = FakeGemini(("127.0.0.1", 0), _Handler)
    server.requests = []
    server.failures = []
    server.delays = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def model_for(server: FakeGemini) -> GeminiModel:
    url = f"http://127.0.0.1:{server.server_port}"
    return GeminiModel("test-key", "test-model", base_url=url)


def test_tool_calls_and_the_models_own_steps_are_returned(gemini: FakeGemini) -> None:
    gemini.steps = [
        {"type": "thought", "signature": "c2lnbmF0dXJl"},
        {
            "type": "function_call",
            "id": "c1",
            "name": "search_tickets",
            "arguments": {"query": "refund"},
        },
    ]

    reply = model_for(gemini).reply("Be kind", [user_said("My refund?")], [TOOL])

    call = reply.tool_calls[0]
    assert (call.id, call.name) == ("c1", "search_tickets")
    assert call.arguments == {"query": "refund"}
    # Gemini rejects a conversation in which its own steps were altered.
    assert reply.steps == gemini.steps


def test_request_contains_everything_and_is_not_stored(gemini: FakeGemini) -> None:
    gemini.steps = [
        {"type": "function_call", "id": "c1", "name": "search_tickets", "arguments": {}}
    ]
    model = model_for(gemini)
    first = model.reply("Be kind", [user_said("My refund?")], [TOOL])
    result = tool_returned(first.tool_calls[0], {"tickets": []})
    gemini.steps = [
        {"type": "model_output", "content": [{"type": "text", "text": " None. "}]}
    ]

    second = model.reply(
        "Be kind", [user_said("My refund?"), *first.steps, result], [TOOL]
    )

    assert second.text == "None."
    request = gemini.requests[-1]
    assert request["store"] is False
    assert request["system_instruction"] == "Be kind"
    assert [tool["name"] for tool in request["tools"]] == ["search_tickets"]
    kinds = [step["type"] for step in request["input"]]
    assert kinds == ["user_input", "function_call", "function_result"]
    assert json.loads(request["input"][-1]["result"]) == {"tickets": []}


@pytest.mark.parametrize(
    ("status", "message", "reason", "limit_reached"),
    [
        (429, "Quota exceeded", "Usage limit reached", True),
        (403, "Forbidden", "API key was not accepted", False),
        (400, "API key not valid", "API key was not accepted", False),
        (404, "Unknown model", "model name is not known", False),
        (400, "Something else", "returned an error (HTTP 400)", False),
    ],
)
def test_errors_get_a_short_reason(
    gemini: FakeGemini, status: int, message: str, reason: str, limit_reached: bool
) -> None:
    gemini.status = status
    gemini.message = message

    with pytest.raises(LanguageModelError) as caught:
        model_for(gemini).reply("", [user_said("Hi")], [])

    assert reason in str(caught.value)
    assert caught.value.limit_reached is limit_reached
    # One retry at most, so the user does not wait long.
    assert len(gemini.requests) <= 2


def test_usage_limit_is_reported_at_once(gemini: FakeGemini) -> None:
    # What Google really answered on 2026-12-23.
    gemini.status = 429
    gemini.retry_after = "47"
    gemini.message = (
        "Rate limit exceeded for model gemini-3.5-flash-lite (limit: 15 requests per "
        "minute on Free Tier). Please retry in 47s or upgrade your tier."
    )

    with pytest.raises(LanguageModelError, match="15 requests per minute") as caught:
        model_for(gemini).reply("", [user_said("Hi")], [])

    assert caught.value.wait_seconds == 47
    # A second request would mean that the library had waited for 47 seconds.
    assert len(gemini.requests) == 1


def test_short_failure_is_tried_again(gemini: FakeGemini) -> None:
    gemini.failures = [503]
    gemini.steps = [
        {"type": "model_output", "content": [{"type": "text", "text": "Hello"}]}
    ]

    assert model_for(gemini).reply("", [user_said("Hi")], []).text == "Hello"
    assert len(gemini.requests) == 2


def test_hanging_request_is_tried_again_once(
    gemini: FakeGemini, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.assistant.llm.TIMEOUT_SECONDS", 0.3)
    gemini.steps = [
        {"type": "model_output", "content": [{"type": "text", "text": "Hello"}]}
    ]

    gemini.delays = [1.0]
    assert model_for(gemini).reply("", [user_said("Hi")], []).text == "Hello"

    gemini.delays = [1.0, 1.0]
    with pytest.raises(LanguageModelError, match="could not be reached"):
        model_for(gemini).reply("", [user_said("Hi")], [])
    assert len(gemini.requests) == 4


def test_empty_answer_is_an_error(gemini: FakeGemini) -> None:
    with pytest.raises(LanguageModelError, match="Empty answer"):
        model_for(gemini).reply("", [user_said("Hi")], [])


def test_unreachable_server_is_an_error() -> None:
    model = GeminiModel("test-key", "test-model", base_url="http://127.0.0.1:9")

    with pytest.raises(LanguageModelError, match="could not be reached"):
        model.reply("", [user_said("Hi")], [])


def test_missing_key_says_what_to_do() -> None:
    with pytest.raises(LanguageModelError, match="GEMINI_API_KEY is not set"):
        MissingModel().reply("", [], [])
