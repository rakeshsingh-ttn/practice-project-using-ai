"""Shared API schemas."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field


def _as_utc(value: datetime) -> datetime:
    """Mark a time from the database as UTC. SQLite returns it without a zone."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]

# A query with a number that does not fit into the database would fail.
RecordId = Annotated[int, Field(ge=1, le=2**63 - 1)]


class ErrorResponse(BaseModel):
    """Canonical API error envelope."""

    detail: str = Field(description="Human-readable error message")
    code: str = Field(description="Machine-readable error code")
    field: str | None = Field(
        default=None,
        description="Optional field name related to the error",
    )
