"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Lets the app run straight after cloning. Refused when APP_ENV=production.
DEV_JWT_SECRET = "local-development-only-secret-do-not-deploy"

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration for the FastAPI application."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="Support Ticket API", alias="APP_NAME")
    app_env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    database_url: str = Field(
        default="sqlite:///./data/tickets.db",
        alias="DATABASE_URL",
    )
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"],
        alias="CORS_ORIGINS",
    )
    api_v1_prefix: str = Field(default="/api/v1", alias="API_V1_PREFIX")
    jwt_secret: SecretStr = Field(
        default=SecretStr(DEV_JWT_SECRET),
        alias="JWT_SECRET",
        min_length=32,
    )
    jwt_expire_minutes: int = Field(
        default=480,
        gt=0,
        alias="JWT_EXPIRE_MINUTES",
    )
    # The MCP server listens on this address and the assistant connects to it.
    mcp_server_url: str = Field(
        default="http://127.0.0.1:8001/mcp",
        alias="MCP_SERVER_URL",
    )
    # Without a key the application works, but the assistant cannot answer.
    gemini_api_key: SecretStr = Field(default=SecretStr(""), alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")
    knowledge_base_dir: Path = Field(
        default=BACKEND_ROOT.parent / "data" / "support_assistant_rag_knowledge_base",
        alias="KNOWLEDGE_BASE_DIR",
    )
    knowledge_index_dir: Path = Field(
        default=BACKEND_ROOT / "data" / "chroma",
        alias="KNOWLEDGE_INDEX_DIR",
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        """Accept comma-separated CORS origins from environment strings."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("app_env")
    @classmethod
    def validate_app_env(cls, value: str) -> str:
        """Restrict app environment to known values."""
        allowed = {"development", "production", "test"}
        if value not in allowed:
            msg = f"APP_ENV must be one of {sorted(allowed)}"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def require_real_secret_in_production(self) -> Self:
        """Stop production from running with the public development secret."""
        if (
            self.app_env == "production"
            and self.jwt_secret.get_secret_value() == DEV_JWT_SECRET
        ):
            msg = "JWT_SECRET must be set when APP_ENV=production"
            raise ValueError(msg)
        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
