"""Shared pytest fixtures."""

import threading
import time
from collections.abc import Generator
from pathlib import Path
from sqlite3 import Connection as SQLiteConnection

import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_db, get_knowledge_base, get_language_model
from app.assistant.knowledge import KnowledgeBase
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import create_app
from app.mcp_server.server import create_server
from app.models.user import User
from tests.fakes import ScriptedModel, embed_words

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _enable_sqlite_foreign_keys(engine: Engine) -> None:
    """Enable FK enforcement on a SQLite engine (mirrors app session setup)."""

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_connection: object, _connection_record: object) -> None:
        if isinstance(dbapi_connection, SQLiteConnection):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()


@pytest.fixture
def migrated_engine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[Engine]:
    """Create a temporary SQLite DB and apply Alembic migrations to head."""
    db_path = tmp_path / "test.db"
    database_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    get_settings.cache_clear()

    alembic_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(database_url, connect_args={"check_same_thread": False})
    _enable_sqlite_foreign_keys(engine)
    try:
        yield engine
    finally:
        engine.dispose()
        get_settings.cache_clear()


@pytest.fixture
def db_session(migrated_engine: Engine) -> Generator[Session]:
    """Yield a session bound to the migrated test database."""
    SessionLocal = sessionmaker(
        bind=migrated_engine,
        autoflush=False,
        autocommit=False,
    )
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def seed_users(db_session: Session) -> list[User]:
    """Insert two support agents."""
    users = [
        User(name="Alice Agent", email="alice@example.com", role="agent"),
        User(name="Bob Agent", email="bob@example.com", role="agent"),
    ]
    db_session.add_all(users)
    db_session.commit()
    for user in users:
        db_session.refresh(user)
    return users


@pytest.fixture
def client() -> Generator[TestClient]:
    """Provide a FastAPI test client without DB overrides."""
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def seed_customers(db_session: Session, seed_users: list[User]) -> list[User]:
    """Insert two customers (requesters) next to the support agents."""
    assert seed_users
    customers = [
        User(name="Dave Customer", email="dave@example.com", role="requester"),
        User(name="Erin Customer", email="erin@example.com", role="requester"),
    ]
    db_session.add_all(customers)
    db_session.commit()
    for customer in customers:
        db_session.refresh(customer)
    return customers


@pytest.fixture
def api_app(migrated_engine: Engine) -> Generator[FastAPI]:
    """Provide the application with get_db bound to the test database."""
    SessionLocal = sessionmaker(
        bind=migrated_engine,
        autoflush=False,
        autocommit=False,
    )

    def override_get_db() -> Generator[Session]:
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    application = create_app()
    application.dependency_overrides[get_db] = override_get_db
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def anonymous_client(api_app: FastAPI) -> Generator[TestClient]:
    """Provide a client that is not logged in."""
    with TestClient(api_app) as test_client:
        yield test_client


@pytest.fixture
def db_client(api_app: FastAPI, seed_users: list[User]) -> Generator[TestClient]:
    """Provide a client logged in as Alice, a support agent.

    Pass headers=auth_headers(user_id) on a request to act as someone else.
    """
    with TestClient(api_app, headers=auth_headers(seed_users[0].id)) as test_client:
        yield test_client


@pytest.fixture
def mcp_url(migrated_engine: Engine) -> Generator[str]:
    """Run the real MCP server on a free port, using the test database."""
    app = create_server(sessionmaker(bind=migrated_engine)).streamable_http_app(
        stateless_http=True, json_response=True
    )
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.005)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="session")
def knowledge_base(tmp_path_factory: pytest.TempPathFactory) -> KnowledgeBase:
    """Index the supplied documents once, with a simple embedder."""
    return KnowledgeBase(
        BACKEND_ROOT.parent / "data" / "support_assistant_rag_knowledge_base",
        tmp_path_factory.mktemp("index"),
        embed=embed_words,
    )


@pytest.fixture
def model() -> ScriptedModel:
    """Provide a language model whose replies are written in the test."""
    return ScriptedModel()


@pytest.fixture
def assistant_app(
    api_app: FastAPI,
    mcp_url: str,
    knowledge_base: KnowledgeBase,
    model: ScriptedModel,
    monkeypatch: pytest.MonkeyPatch,
) -> FastAPI:
    """Provide the application with a real MCP server and a scripted model."""
    monkeypatch.setenv("MCP_SERVER_URL", mcp_url)
    get_settings.cache_clear()
    api_app.dependency_overrides[get_language_model] = lambda: model
    api_app.dependency_overrides[get_knowledge_base] = lambda: knowledge_base
    return api_app


def auth_headers(user_id: int) -> dict[str, str]:
    """Build the Authorization header for a logged-in user."""
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}
