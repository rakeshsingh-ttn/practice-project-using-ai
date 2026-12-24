# API Contract

**Base URL:** `http://localhost:8000/api/v1`
**Content-Type:** `application/json`
**Active user:** `Authorization: Bearer <token>` header, from `POST /auth/login` (required everywhere except login and health)

> This is a planning contract. Update when implementation diverges.
> **Locked decisions:** `/api/v1` prefix; invalid status → **409**; CSV ticket fields only.

---

## Common Types

### TicketStatus (enum)
`Open` | `In Progress` | `Resolved` | `Closed` | `Cancelled`

### Priority (enum)
`low` | `medium` | `high`

### Error Response
```json
{
  "detail": "Cannot transition from Open to Closed",
  "code": "INVALID_STATUS_TRANSITION"
}
```

Optional `field` for validation errors.

---

## Validation Rules

| Field / Context | Rule | HTTP |
|-----------------|------|------|
| `title` | Required; trimmed length 1–255 | 422 |
| `description` | Required; trimmed length ≥ 1 | 422 |
| `priority` | `low` \| `medium` \| `high` | 422 |
| `assigned_to` | Null OK; else must exist in `users` | 422 |
| `status` (create) | Ignored if sent; always set to `Open` | — |
| `status` (PATCH fields) | Not accepted on general PATCH | 422 |
| `status` (transition) | Must be allowed from current | **409** |
| `message` (comment) | Required; trimmed length 1–5000 | 422 |
| `Authorization` | Valid, unexpired token | **401** |
| Role | Must allow the operation (see [business-rules.md](./business-rules.md) §1) | **403** |

---

## Health

### `GET /health` (unversioned — `http://localhost:8000/health`)
**Response 200**
```json
{ "status": "ok" }
```

---

## Authentication

### `POST /auth/login`
**Request**
```json
{ "email": "dave@example.com", "password": "..." }
```

**Response 200**
```json
{
  "access_token": "<jwt>",
  "token_type": "bearer",
  "user": { "id": 4, "name": "Dave Customer", "email": "dave@example.com", "role": "requester" }
}
```

**Response 401** — `INVALID_CREDENTIALS`, the same for an unknown email and a wrong password

### `GET /auth/me`
**Response 200** — The logged-in user

---

## Users

### `GET /users`
List users (for names and the assignee dropdown). Customers see only staff and themselves.

**Response 200**
```json
[
  { "id": 1, "name": "Alice Agent", "email": "alice@example.com", "role": "agent" }
]
```

---

## Tickets

> **Route order:** Register `GET /tickets/export` before `GET /tickets/{id}`.

### `GET /tickets`
List tickets with optional filters. Customers only ever get their own tickets, whatever `created_by` says.

**Query params:**
| Param | Type | Description |
|-------|------|-------------|
| `q` | string | Search title/description (case-insensitive) |
| `status` | TicketStatus | Filter by status |
| `priority` | Priority | Filter by priority |
| `assigned_to` | int | Filter by assignee user ID |
| `created_by` | int | Filter by creator user ID |
| `created_after` | datetime (ISO 8601) | Only tickets with `created_at` ≥ this value |
| `skip` | int | Pagination offset (default 0) |
| `limit` | int | Page size (default 50, max 100) |

**Response 200**
```json
{
  "items": [
    {
      "id": 1,
      "title": "Login issue",
      "description": "Cannot reset password",
      "priority": "high",
      "status": "Open",
      "assigned_to": 2,
      "created_by": 1,
      "created_at": "2026-07-24T08:00:00Z",
      "updated_at": "2026-07-24T08:00:00Z"
    }
  ],
  "total": 1
}
```

### `POST /tickets`
Create ticket. `created_by` is the logged-in user. Status always `Open`.

**Request**
```json
{
  "title": "Login issue",
  "description": "Cannot reset password",
  "priority": "high",
  "assigned_to": 2
}
```

**Response 201** — Ticket object (status = `Open`)
**Response 403** — A customer sent `assigned_to`
**Response 422** — Validation error

### `GET /tickets/{id}`
**Response 200** — Ticket object with nested comments ordered by `created_at` ASC:
```json
{
  "id": 1,
  "title": "...",
  "description": "...",
  "priority": "high",
  "status": "Open",
  "assigned_to": 2,
  "created_by": 1,
  "created_at": "...",
  "updated_at": "...",
  "comments": [
    {
      "id": 1,
      "ticket_id": 1,
      "message": "Investigating",
      "created_by": 2,
      "created_at": "..."
    }
  ]
}
```

**Response 404** — Ticket not found, or it belongs to another customer

### `PATCH /tickets/{id}`
Update fields (**not** status). Status key in body → 422.

**Request** (all optional)
```json
{
  "title": "Updated title",
  "description": "Updated description",
  "priority": "medium",
  "assigned_to": 3
}
```

**Response 200** — Updated ticket
**Response 403** — A customer sent `priority` or `assigned_to`
**Response 404** — Not found
**Response 422** — Validation error (including unknown assignee, status field present)

### `PATCH /tickets/{id}/status`
Change status via state machine.

**Request**
```json
{ "status": "In Progress" }
```

**Response 200** — Updated ticket
**Response 403** — A customer asked for a status other than `Cancelled` or `Closed`
**Response 409** — Invalid transition (`INVALID_STATUS_TRANSITION`)
**Response 404** — Not found

### `GET /tickets/export`
Export tickets created by the logged-in user as CSV.

**Query params:** Optional list filters (`q`, `status`, `priority`, `assigned_to`, `created_after`, `skip`, `limit`) apply **within** the user's own tickets. Do not pass `created_by` (server overrides).

**Response 200**
- `Content-Type: text/csv`
- `Content-Disposition: attachment; filename="my-tickets.csv"`

**CSV columns:** id, title, description, priority, status, assigned_to, created_by, created_at, updated_at

### `GET /tickets/stats`
Dashboard aggregations for charts (respects the same list filters, including `created_after`).

**Response 200**
```json
{
  "by_status": { "Open": 12, "Closed": 40 },
  "by_priority": { "low": 10, "medium": 30, "high": 12 },
  "by_status_priority": [
    { "status": "Open", "priority": "high", "count": 3 }
  ],
  "created_by_month": [{ "month": "2025-01", "count": 18 }],
  "status_by_month": [
    { "month": "2025-01", "status": "Closed", "count": 9 }
  ]
}
```

---

## Comments

### `POST /tickets/{id}/comments`
Allowed for any ticket status including Closed/Cancelled.

**Request**
```json
{ "message": "Customer confirmed fix" }
```

**Response 201** — Comment object
**Response 404** — Ticket not found
**Response 422** — Empty/oversized message

---

## Assistant

All endpoints work on the logged-in user's own conversations. See
[ai-assistant.md](./ai-assistant.md).

### `POST /assistant/messages`
Send a message. Without `conversation_id`, a new conversation starts.

**Request**
```json
{ "text": "What is the status of ticket #123?", "conversation_id": 7 }
```

**Response 201**
```json
{
  "conversation_id": 7,
  "message": {
    "id": 42,
    "role": "assistant",
    "text": "Ticket #123 is In Progress.",
    "created_at": "2026-12-23T10:00:00Z",
    "sources": [
      { "number": 1, "document": "02_priority_and_sla.md", "heading": "...", "text": "..." }
    ],
    "trace": [{ "kind": "tickets", "text": "get_ticket_details(ticket_id=123): OK" }],
    "action": null
  }
}
```

When the assistant proposes a change, `action` describes it. Nothing has happened yet:
```json
{
  "id": 5,
  "tool": "create_ticket",
  "status": "pending",
  "confirm_label": "Create ticket",
  "fields": [{ "label": "Title", "value": "Login shows error 500" }],
  "similar_tickets": [{ "id": 1007, "title": "Login fails", "status": "Open" }]
}
```

`status` is `pending`, `running`, `done`, `cancelled` (the user said no), `refused` (the
application said no) or `unknown` (no answer, so it may have happened).

If the model or the MCP server is not available, the response is still 201, and the
message says what does not work.

**Response 404** — `CONVERSATION_NOT_FOUND`, also for another user's conversation
**Response 422** — `text` is empty or longer than 4000 characters

### `POST /assistant/actions/{id}/decision`
Confirm or decline a proposed change. `add_to_existing` adds the text to a similar ticket
instead of creating a new one.

**Request**
```json
{ "decision": "confirm" }
```
```json
{ "decision": "add_to_existing", "ticket_id": 1007 }
```

**Response 200** — Same shape as for a message, with the real result
**Response 404** — `ACTION_NOT_FOUND`, also for another user's action
**Response 409** — `ACTION_ALREADY_DECIDED`, for example after a double click
**Response 422** — `NOT_OFFERED`: the ticket is not one of `similar_tickets`

### `GET /assistant/conversations`
**Response 200** — The 50 latest conversations: `id`, `title`, `updated_at`

### `GET /assistant/conversations/{id}`
**Response 200** — One conversation with its `messages`

### `GET /assistant/status`
Which parts work. The model is not called, so `ok` only means that a key is set.

**Response 200**
```json
{
  "model": { "ok": true, "detail": "gemini-3.5-flash-lite" },
  "knowledge_base": { "ok": true, "detail": "24 passages" },
  "ticket_tools": { "ok": false, "detail": "The ticket system did not respond" }
}
```

---

## MCP Tools

**Server:** `http://127.0.0.1:8001/mcp` (streamable HTTP), started with
`uv run python -m app.mcp_server`
**Login:** the same `Authorization: Bearer <token>` as the REST API

| Tool | Arguments | Changes data |
|------|-----------|--------------|
| `get_ticket_details` | `ticket_id` | No |
| `search_tickets` | `query`, `active_only`, `own_only` | No |
| `create_ticket` | `title`, `description`, `priority` | Yes |
| `add_ticket_comment` | `ticket_id`, `comment` | Yes |
| `update_ticket_status` | `ticket_id`, `status` | Yes |

The same rules apply as in the REST API. Errors have the same codes, for example
`TICKET_NOT_FOUND: Ticket not found`. The server does not ask for a confirmation: that is
the job of the client, and the assistant always does it.

---

## Status Transition Matrix (Reference)

| From | Allowed To |
|------|------------|
| Open | In Progress, Cancelled |
| In Progress | Resolved, Cancelled |
| Resolved | Closed |
| Closed | *(none)* |
| Cancelled | *(none)* |

Same-status transitions (e.g. Open → Open) are **invalid** → 409.

---

## HTTP Status Code Summary

| Code | Usage |
|------|-------|
| 200 | Success (GET, PATCH) |
| 201 | Created (POST) |
| 401 | Not logged in, or the token is invalid or expired |
| 403 | Logged in, but the role does not allow this |
| 409 | Invalid status transition |
| 404 | Resource not found |
| 422 | Validation error |
| 500 | Unexpected server error (no stack trace in body) |

---

## CORS (Development)

Allow `http://localhost:5173` with credentials if needed. Allow headers `Authorization` and `Content-Type`.

---

## Changelog

| Date | Change |
|------|--------|
| 2026-07-24 | Initial contract |
| 2026-07-24 | Design review: lock 409; validation table; export/route notes; X-User-Id errors |
| 2026-07-27 | Implementation verified: all endpoints live, incl. `GET /tickets/export` (CSV) matching this contract |
| 2026-07-28 | Added optional `created_after` query filter on list/export for dashboard date-range presets |
| 2026-12-23 | **Breaking:** login tokens replace `X-User-Id`; all endpoints except health and login need one; role rules added (401, 403) |
| 2026-12-23 | Assistant endpoints and MCP tools added |
