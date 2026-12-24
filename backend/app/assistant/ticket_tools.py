"""MCP client: calls the ticket tools on behalf of the logged-in user."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Generator
from dataclasses import dataclass, field
from typing import Any

import anyio
import httpx2
from mcp import Client, ConnectionClosedError, MCPError

from app.assistant.llm import ToolDefinition

logger = logging.getLogger(__name__)

# "Error executing tool X: TICKET_NOT_FOUND: Ticket not found"
_ERROR_TEXT = re.compile(
    r"^(?:Error executing tool \w+: )?(?:(?P<code>[A-Z][A-Z_]+): )?(?P<message>.*)$",
    re.DOTALL,
)


class TicketToolsError(Exception):
    """The MCP server could not be reached, or it did not answer.

    may_have_run matters for changes. When it is True, the server may have made the
    change before the connection failed, so nobody may assume that it did not.
    """

    def __init__(self, message: str, *, may_have_run: bool) -> None:
        super().__init__(message)
        self.may_have_run = may_have_run


@dataclass(frozen=True)
class ToolOutcome:
    """The answer of a tool. A refusal, such as "not found", is an answer too."""

    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""
    error: str = ""


class _BearerToken(httpx2.Auth):
    def __init__(self, token: str) -> None:
        self._token = token

    def auth_flow(
        self, request: httpx2.Request
    ) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


class TicketTools:
    """The ticket tools, used with one user's own login token.

    The token is passed on unchanged, so the assistant can never do more than the
    user could do in the application. The MCP library is asynchronous and the rest of
    the backend is not, so each call runs its own short event loop.
    """

    def __init__(self, url: str, token: str, *, timeout_seconds: float = 10.0) -> None:
        self._url = url
        self._auth = _BearerToken(token)
        self._timeout_seconds = timeout_seconds

    def list_tools(self) -> list[ToolDefinition]:
        """Ask the server which tools it offers."""

        async def list_all(client: Client) -> list[ToolDefinition]:
            return [
                ToolDefinition(tool.name, tool.description or "", tool.input_schema)
                for tool in (await client.list_tools()).tools
            ]

        return self._run(list_all)

    def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        """Call one tool. Raises TicketToolsError if there is no answer."""

        async def call_tool(client: Client) -> ToolOutcome:
            result = await client.call_tool(name, arguments)
            if not result.is_error:
                return ToolOutcome(ok=True, data=result.structured_content or {})
            text = " ".join(getattr(part, "text", "") for part in result.content)
            match = _ERROR_TEXT.match(text)
            return ToolOutcome(
                ok=False,
                error_code=(match["code"] if match else None) or "TOOL_ERROR",
                error=match["message"] if match else text,
            )

        outcome = self._run(call_tool)
        logger.info(
            "ticket_tool name=%s ok=%s code=%s", name, outcome.ok, outcome.error_code
        )
        return outcome

    def _run[T](self, operation: Callable[[Client], Awaitable[T]]) -> T:
        async def connect_and_run() -> T:
            async with Client(
                self._url,
                auth=self._auth,
                read_timeout_seconds=self._timeout_seconds,
                keep_open_on_network_error=True,
            ) as client:
                return await operation(client)

        try:
            return anyio.run(connect_and_run)
        except (MCPError, ExceptionGroup) as raised:
            error: Exception = raised
            # The library wraps errors in groups, one for each background task group.
            while isinstance(error, ExceptionGroup):
                error = error.exceptions[0]
            never_connected = isinstance(error, ConnectionClosedError) and isinstance(
                error.__cause__, httpx2.ConnectError
            )
            logger.warning("ticket_tools_unavailable url=%s error=%r", self._url, error)
            raise TicketToolsError(
                "The ticket system did not respond", may_have_run=not never_connected
            ) from error
