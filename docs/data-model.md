# Data Model

## Entity Relationship Diagram

```
┌─────────────┐       ┌─────────────┐       ┌─────────────┐
│    User     │       │   Ticket    │       │   Comment   │
├─────────────┤       ├─────────────┤       ├─────────────┤
│ id (PK)     │◄──┐   │ id (PK)     │◄──────│ id (PK)     │
│ name        │   │   │ title       │       │ ticket_id   │
│ email       │   ├───│ created_by  │       │ message     │
│ role        │   │   │ assigned_to │───┐   │ created_by  │──┐
└─────────────┘   │   │ priority    │   │   │ created_at  │  │
                  │   │ status      │   │   └─────────────┘  │
                  └───│ description │   │                      │
                      │ created_at  │   └──────────────────────┘
                      │ updated_at  │
                      └─────────────┘
```

## Tables

### `users`

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| id | INTEGER | PK, autoincrement | |
| name | VARCHAR(255) | NOT NULL | |
| email | VARCHAR(255) | NOT NULL, UNIQUE | |
| role | VARCHAR(50) | NOT NULL | `agent`, `admin` or `requester` |
| password_hash | VARCHAR(255) | NULLABLE | bcrypt; without one, login is not possible |

**Seed:** 3–5 users for assignee dropdown and comment authors.

---

### `tickets`

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| id | INTEGER | PK, autoincrement | |
| title | VARCHAR(255) | NOT NULL | |
| description | TEXT | NOT NULL | |
| priority | VARCHAR(20) | NOT NULL | `low`, `medium`, `high` |
| status | VARCHAR(20) | NOT NULL, DEFAULT `Open` | See state machine |
| assigned_to | INTEGER | FK → users.id, NULLABLE | |
| created_by | INTEGER | FK → users.id, NOT NULL | |
| created_at | DATETIME | NOT NULL | UTC |
| updated_at | DATETIME | NOT NULL | UTC |

**Indexes (recommended):**
- `idx_tickets_status`
- `idx_tickets_created_by`
- `idx_tickets_assigned_to`

---

### `comments`

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| id | INTEGER | PK, autoincrement | |
| ticket_id | INTEGER | FK → tickets.id, NOT NULL, ON DELETE CASCADE | |
| message | TEXT | NOT NULL | |
| created_by | INTEGER | FK → users.id, NOT NULL | |
| created_at | DATETIME | NOT NULL | UTC |

**Index:** `idx_comments_ticket_id`

---

### `conversations`, `messages`, `assistant_actions`

The memory of the AI assistant. It holds what was said, never a copy of a ticket or a
document. Deleting a conversation also deletes its messages and actions.

**`conversations`** — one chat of one user

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| id | INTEGER | PK, autoincrement | |
| user_id | INTEGER | FK → users.id, NOT NULL, indexed | Every query filters by it |
| title | VARCHAR(120) | NOT NULL | Start of the first message |
| summary | TEXT | NOT NULL | Older messages in short form |
| summarized_until | INTEGER | NOT NULL | Id of the last message in the summary |
| created_at, updated_at | DATETIME | NOT NULL | UTC |

**`messages`**

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| id | INTEGER | PK, autoincrement | |
| conversation_id | INTEGER | FK → conversations.id, NOT NULL, indexed | |
| role | VARCHAR(20) | NOT NULL | `user` or `assistant` |
| text | TEXT | NOT NULL | |
| details | JSON | NOT NULL | Sources, steps and mentioned tickets of an answer |
| action_id | INTEGER | FK → assistant_actions.id, NULLABLE | The change this message asks about |
| created_at | DATETIME | NOT NULL | UTC |

**`assistant_actions`** — every proposed change, with the decision and the outcome

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| id | INTEGER | PK, autoincrement | |
| conversation_id | INTEGER | FK → conversations.id, NOT NULL, indexed | |
| tool | VARCHAR(50) | NOT NULL | MCP tool |
| arguments | JSON | NOT NULL | Exactly what is sent after the confirmation |
| ticket_title | VARCHAR(255) | NOT NULL | For the question to the user |
| similar | JSON | NOT NULL | Existing tickets about the same problem |
| must_choose | BOOLEAN | NOT NULL | A plain "yes" is not enough |
| status | VARCHAR(20) | NOT NULL | `pending`, `running`, `done`, `cancelled`, `refused`, `unknown` |
| ticket_id | INTEGER | NULLABLE | The ticket that was created or changed |
| created_at, decided_at | DATETIME | | UTC |

---

## Enumerations

### TicketStatus
| Value | Terminal? |
|-------|-----------|
| Open | No |
| In Progress | No |
| Resolved | No |
| Closed | Yes |
| Cancelled | Yes |

### Priority
`low` | `medium` | `high`

### UserRole
`agent` | `admin` | `requester` — see [business-rules.md](./business-rules.md) §1

---

## State Machine (Domain Rule)

Not stored as separate table. Enforced in application layer.

```
Open ──► In Progress ──► Resolved ──► Closed
  │            │
  │            └──► Cancelled
  └──► Cancelled
```

---

## SQLAlchemy Model Conventions

- Table names: plural snake_case (`tickets`, `users`, `comments`)
- Model classes: singular PascalCase (`Ticket`, `User`, `Comment`)
- Use `Mapped[str]`, `mapped_column`, `relationship()` (SQLAlchemy 2.x style)
- `Ticket.comments`: one-to-many, ordered by `created_at` asc
- `Ticket.assignee` / `Ticket.creator`: many-to-one to `User`

---

## Alembic

- Initial migration: create all three tables
- Subsequent migrations: one concern per revision
- Location: `backend/alembic/versions/`

---

## Seed Data Strategy

Script: `scripts/seed_db.py` or Alembic data migration.

**Users:** 3 users (1 admin, 2 agents)  
**Tickets:** 5–10 tickets across all statuses for demo  
**Comments:** 2–3 per active ticket

Seed must be idempotent or documented as "reset DB first."

---

## Assumptions

- No soft delete; tickets are permanent for assessment
- `assigned_to` nullable = unassigned
- Description required on create (empty/whitespace string rejected)
- Title required; trimmed length 1–255
- Comment message required; trimmed length 1–5000
- Comments and field updates allowed on Closed/Cancelled tickets
- Status transitions for Closed/Cancelled always rejected

---

## Validation Summary (Schema + App)

| Constraint | Enforced In |
|------------|-------------|
| NOT NULL / FK / lengths | DB + Alembic |
| Enums (status, priority) | Pydantic + service |
| State machine | Service only |
| Assignee exists | Service / FK |
| Creator | The logged-in user |

---

## Future Extensions (Stretch)

- `ticket_history` audit table for status changes
- UUID primary keys
