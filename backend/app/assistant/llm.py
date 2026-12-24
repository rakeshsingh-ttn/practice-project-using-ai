"""The language model, behind a small interface so that another one can be used."""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

# One entry of a conversation, in the format of the Gemini Interactions API.
Step = dict[str, Any]

# Normal answers take 1 to 4 seconds, the slowest took 10. A few requests hang.
TIMEOUT_SECONDS = 20.0
# A second try helps after these. None means a timeout or a broken connection. The usage
# limit (429) is not here, because the user should hear about it at once.
WORTH_A_RETRY = {None, 408, 500, 502, 503, 504, 529}
RETRY_DELAY_SECONDS = 0.5


class LanguageModelError(Exception):
    """The model gave no usable answer."""

    def __init__(
        self,
        reason: str,
        *,
        limit_reached: bool = False,
        wait_seconds: int | None = None,
    ) -> None:
        super().__init__(reason)
        self.limit_reached = limit_reached
        # How long to wait before the next try, if the model said so.
        self.wait_seconds = wait_seconds


@dataclass(frozen=True)
class ToolDefinition:
    """A tool that the model may ask for. The parameters are a JSON Schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    """The model asks for a tool. Nothing has run yet: the workflow decides."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ModelReply:
    """An answer, or a request for tools."""

    text: str
    tool_calls: list[ToolCall]
    # The model's own steps. They go back unchanged with the next request.
    steps: list[Step]


class LanguageModel(Protocol):
    """What the workflow needs from a language model."""

    @property
    def name(self) -> str:
        """Name of the model, shown on the status page."""

    def reply(
        self, instructions: str, steps: list[Step], tools: list[ToolDefinition]
    ) -> ModelReply:
        """Continue the conversation. Raises LanguageModelError if that fails."""


def user_said(text: str) -> Step:
    """Build the step for a message of the user."""
    return {"type": "user_input", "content": [{"type": "text", "text": text}]}


def assistant_said(text: str) -> Step:
    """Build the step for an earlier answer of the assistant."""
    return {"type": "model_output", "content": [{"type": "text", "text": text}]}


def tool_returned(call: ToolCall, result: dict[str, Any], *, ok: bool = True) -> Step:
    """Build the step that answers a tool call."""
    return {
        "type": "function_result",
        "call_id": call.id,
        "name": call.name,
        "result": json.dumps(result, ensure_ascii=False, default=str),
        "is_error": not ok,
    }


class MissingModel:
    """Used when no API key is set. The rest of the application still works."""

    name = "none"

    def reply(
        self, instructions: str, steps: list[Step], tools: list[ToolDefinition]
    ) -> ModelReply:
        """Explain what is missing."""
        raise LanguageModelError("GEMINI_API_KEY is not set")


class GeminiModel:
    """Google Gemini through its Interactions API."""

    def __init__(self, api_key: str, name: str, base_url: str | None = None) -> None:
        self.name = name
        # The library's types for conversation steps are unions of some fifty classes,
        # which plain dictionaries do not match.
        self._client: Any = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                base_url=base_url,
                # See _send. The library would not try again after a timeout, and it
                # would wait silently for up to a minute at the usage limit.
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def reply(
        self, instructions: str, steps: list[Step], tools: list[ToolDefinition]
    ) -> ModelReply:
        """Continue the conversation. Raises LanguageModelError if that fails."""
        try:
            interaction = self._send(
                model=self.name,
                system_instruction=instructions,
                input=steps,
                tools=[
                    {
                        "type": "function",
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    }
                    for tool in tools
                ],
                generation_config={"thinking_level": "low"},
                # Conversations are kept in our own database, not at Google.
                store=False,
                timeout=TIMEOUT_SECONDS,
            )
        except Exception as exc:
            error = _explain(exc)
            logger.warning("language_model_failed model=%s reason=%s", self.name, error)
            raise error from exc

        calls = [
            ToolCall(step.id, step.name, step.arguments)
            for step in interaction.steps or []
            if step.type == "function_call"
        ]
        text = (interaction.output_text or "").strip()
        if not calls and not text:
            raise LanguageModelError(f"Empty answer (status {interaction.status})")
        usage = interaction.usage
        logger.info(
            "language_model model=%s tool_calls=%s input_tokens=%s output_tokens=%s",
            self.name,
            len(calls),
            usage.total_input_tokens if usage else None,
            usage.total_output_tokens if usage else None,
        )
        return ModelReply(
            text=text,
            tool_calls=calls,
            steps=[step.model_dump() for step in interaction.steps or []],
        )

    def _send(self, **request: Any) -> Any:
        """Send a request, and try once more after a short failure."""
        try:
            return self._client.interactions.create(**request)
        except Exception as exc:
            if getattr(exc, "status_code", None) not in WORTH_A_RETRY:
                raise
            logger.info(
                "language_model_retry model=%s reason=%s", self.name, _explain(exc)
            )
        time.sleep(RETRY_DELAY_SECONDS)
        return self._client.interactions.create(**request)


def _explain(error: Exception) -> LanguageModelError:
    """Turn a library error into a short reason, without copying request data."""
    status = getattr(error, "status_code", None)
    if status == 429:
        limit = re.search(r"limit: (\d+ requests per \w+)", str(error))
        headers = getattr(getattr(error, "response", None), "headers", {})
        seconds = headers.get("retry-after", "")
        return LanguageModelError(
            f"Usage limit reached ({limit[1] if limit else 'HTTP 429'})",
            limit_reached=True,
            wait_seconds=int(seconds) if seconds.isdigit() else None,
        )
    if status in {401, 403} or "api key" in str(error).lower():
        return LanguageModelError(f"The API key was not accepted (HTTP {status})")
    if status == 404:
        return LanguageModelError("The model name is not known (HTTP 404)")
    if status is not None:
        return LanguageModelError(f"The model returned an error (HTTP {status})")
    return LanguageModelError(
        f"The model could not be reached ({type(error).__name__})"
    )
