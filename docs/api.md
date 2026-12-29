# API

A running server documents every route at `/api/docs` (OpenAPI at `/api/openapi.json`). All routes start with `/api/v1`.

**Sign in.** `POST /auth/login` sets a session cookie. Programs can send the same token as `Authorization: Bearer <token>`. With the cookie, every request that changes something also needs the header `x-hyb-client` with any value.

**Errors** have one form: `{"error": {"code": "not_found", "message": "...", "request_id": "..."}}`. Validation errors (422) add `fields`. Another user's item answers 404, like a missing one.

**Lists** take `limit` and `offset` and return `{"items": [...], "total": n}`.

**Streams** are server-sent events. `POST /conversations/{id}/messages` sends `start`, `status`, `delta` (text), then `done` with the stored message, or `error`. Closing the connection stops the answer and keeps the part written so far. `GET /tasks/{id}/events` sends numbered events, continues after `Last-Event-ID`, and finishes with `end`.

**Repeating safely.** `POST /tasks` accepts an `Idempotency-Key` header; the same key returns the same task.

Example:

```sh
curl -c jar -H 'x-hyb-client: cli' -H 'content-type: application/json' \
  -d '{"email":"me@example.com","password":"..."}' http://localhost:8000/api/v1/auth/login
curl -b jar -H 'x-hyb-client: cli' -F file=@report.pdf http://localhost:8000/api/v1/files
curl -b jar -H 'x-hyb-client: cli' -H 'content-type: application/json' \
  -d '{"objective":"List the main risks in this report","file_ids":["FILE_ID"]}' http://localhost:8000/api/v1/tasks
```
