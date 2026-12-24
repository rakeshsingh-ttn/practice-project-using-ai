# Security

Basic security practices suitable for this assessment. **Not over-engineered** — proportional to a local demo app.

---

## 1. Secrets Management

| Practice | Implementation |
|----------|----------------|
| No secrets in Git | `.env` gitignored; `.env.example` with placeholders |
| No hardcoded keys | Use environment variables |
| Rotate if leaked | Immediate removal + rotation if accidental commit |

---

## 2. Input Validation

| Layer | Control |
|-------|---------|
| API | Pydantic v2 — type, length, enum constraints |
| Business | Service layer state machine and rules |
| DB | NOT NULL, FK, length limits in schema |

**Reject:** Oversized strings, invalid enums, malformed IDs.

---

## 3. SQL Injection Prevention

- Use SQLAlchemy ORM / parameterized queries only
- **Never** concatenate user input into raw SQL strings
- Repository layer encapsulates all queries

---

## 4. Authentication & Authorization

The first version trusted an `X-User-Id` header, so any client could act as any
user. That was replaced before the AI assistant was added, because an assistant
can only respect permissions that the application enforces.

**Who are you?** (`app/core/security.py`, `app/services/auth_service.py`)
- `POST /auth/login` checks a bcrypt password hash and returns a signed JWT.
- The token holds only the user id. The role is read from the database on every
  request, so a role change takes effect immediately.
- Signature, expiry, issuer and audience are all checked.
- Every failed login gives the same message and takes about the same time, so it
  does not reveal which emails exist.

**What may you do?** (`app/services/access_policy.py`)
- All access rules are in this one file, and services apply them. A service cannot
  be built without the logged-in user, so an endpoint cannot forget the check.
- Another customer's ticket gives the same 404 as a missing one, so guessing ids
  reveals nothing.
- Hiding buttons in the frontend is only a convenience. The server decides.

See [business-rules.md](./business-rules.md) §1 for the full rules.

---

## 5. CORS

```python
# Development only — explicit origins
allow_origins=["http://localhost:5173"]
allow_credentials=True
allow_methods=["GET", "POST", "PATCH", "OPTIONS"]
allow_headers=["Authorization", "Content-Type"]
```

**Do not** use `allow_origins=["*"]` with credentials.

---

## 6. Error Handling

| Do | Don't |
|----|-------|
| Return generic message to client | Expose stack traces |
| Log full exception server-side | Log secrets or passwords |
| Use consistent error JSON | Leak internal paths |

---

## 7. HTTP Headers (Stretch)

If deploying beyond localhost:
- Consider security headers middleware (CSP, X-Content-Type-Options)
- Not required for local assessment

---

## 8. Dependency Security

| Practice | Tool |
|----------|------|
| Pin versions | `pyproject.toml`, `package-lock.json` |
| Audit (optional) | `uv pip audit`, `npm audit` |
| Minimal deps | Only add what is needed |

---

## 9. CSV Export

| Risk | Mitigation |
|------|------------|
| Data leak across users | Server filters by the logged-in user's id |
| CSV injection | Escape fields starting with `=`, `+`, `-`, `@` if exporting user content |

---

## 10. File System

- SQLite DB in `backend/data/` — gitignored
- No user file uploads in core (no upload attack surface)

---

## 11. Pre-Commit & CI Checks

- Secret scanning (manual review + gitignore)
- No `.env` in staged files
- Optional: `detect-secrets` pre-commit hook (stretch)

---

## 12. Security Review Checklist

Before submission:

- [ ] No API keys, tokens, or passwords in repo history
- [ ] `.env.example` has no real values
- [ ] CORS restricted to dev origin
- [ ] All inputs validated via Pydantic
- [ ] State machine cannot be bypassed via direct DB edit from API
- [ ] Error responses do not include stack traces

---

## 13. AI Assistant

A language model can be tricked, so nothing important depends on it.

| Risk | Protection |
|------|------------|
| Reading other customers' tickets | The MCP server checks the user's own token and uses the same services as the REST API |
| Changes that nobody asked for | Every change waits for the user's confirmation, which does not go through the model |
| Orders hidden in tickets or documents | Treated as data. They cannot give more rights or skip the confirmation |
| Dangerous content in answers | Shown as plain text. Only ticket numbers become links, inside the application |
| Personal data sent to Gemini | The user's name, email and id are not sent. Ticket text is, so use demo data only |

Details: [ai-assistant.md](./ai-assistant.md) §4.

---

## 14. Known Limitations (Document in README)

1. A login token cannot be revoked before it expires (8 hours by default)
2. SQLite — not hardened for multi-tenant production
3. No rate limiting, including on login attempts and assistant messages
4. No HTTPS in local dev

---

## Related

- [business-rules.md](./business-rules.md) — who may do what
- `.cursor/rules/05-code-review.md`
