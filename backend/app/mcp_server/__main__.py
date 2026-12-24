"""Runs the MCP server: uv run python -m app.mcp_server"""

from __future__ import annotations

from contextlib import suppress
from urllib.parse import urlsplit

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.mcp_server.server import create_server


def main() -> None:
    """Serve the ticket tools over HTTP at MCP_SERVER_URL."""
    settings = get_settings()
    configure_logging(settings.log_level)
    address = urlsplit(settings.mcp_server_url)
    create_server().run(
        "streamable-http",
        host=address.hostname or "127.0.0.1",
        port=address.port or 8001,
        streamable_http_path=address.path or "/mcp",
        stateless_http=True,
        json_response=True,
    )


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):  # Ctrl-C is the normal way to stop it.
        main()
