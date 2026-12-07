# API Reference

Base path: `/api`. Interactive docs: `/docs` (Swagger) and `/redoc`.

All responses use Pydantic schemas (never raw ORM objects). Errors use a
consistent envelope:

```json
{ "error": { "code": "not_found", "message": "Conversation not found" } }
```

Stack traces are never returned to clients; unexpected errors are logged
server-side and returned as a generic 500.

---

## Health

### `GET /api/health`
```json
{
  "status": "ok",
  "backend": "online",
  "database": "connected",
  "ai_provider": "ready",
  "telegram": "connected",
  "version": "0.1.0",
  "timestamp": "2026-01-01T00:00:00Z"
}
```
`database` ∈ `connected|disconnected`. `ai_provider` ∈ `ready|mock|not_configured|error`.
`telegram` ∈ `disabled|connecting|connected|error`.
No credentials or secrets are ever included.

---

## Conversations

### `GET /api/conversations?limit=&offset=&search=`
Paginated list for the current user, ordered by `updated_at DESC`.
```json
{ "items": [ { "id": 1, "title": "…", "created_at": "…", "updated_at": "…" } ],
  "total": 1, "limit": 50, "offset": 0 }
```

### `POST /api/conversations`
Body: `{ "title": "optional" }` → `201` with the created conversation.

### `GET /api/conversations/{id}`
Conversation with its messages (up to 200). `404` if not found / not owned.

### `PUT /api/conversations/{id}`
Body: `{ "title": "New title" }` → updated conversation.

### `DELETE /api/conversations/{id}`
`204`. Cascades to messages.

### `GET /api/conversations/{id}/messages?limit=&offset=`
Paginated messages (chronological).

---

## Chat

### `POST /api/chat`
Non-streaming. Body:
```json
{ "conversation_id": 1, "message": "Hello" }   // conversation_id optional → new
```
Returns the persisted user + assistant messages, conversation id, and title.

### `POST /api/chat/stream`
Streaming over **SSE** (`text/event-stream`). Each frame is `data: {json}`:

| `type` | Payload | Meaning |
|--------|---------|---------|
| `meta` | `conversation_id`, `user_message_id` | sent first |
| `title` | `title` | first turn only |
| `chunk` | `text` | a response delta — append it |
| `done` | `message_id` | assistant reply persisted |
| `error` | `message` | user-safe error; show Retry |

Aborting the request (client "Stop") cancels generation; the server detects the
disconnect and stops cleanly. The user message is always persisted first.

---

## Settings

### `GET /api/settings`
```json
{
  "appearance": { "theme": "dark" },
  "ai": { "provider": "mock", "model": "claude-sonnet-4-5", "response_style": "balanced" },
  "conversation": { "enter_to_send": true, "show_timestamps": true },
  "privacy": { "save_history": true, "memory_enabled": false },
  "system": { "backend": "online", "database": "connected", "ai": "mock", "app_version": "0.1.0" }
}
```
The `system` block is read-only and reflects real runtime state.

### `PUT /api/settings`
Body may include any subset of `appearance | ai | conversation | privacy`. Only
provided sections are updated; returns the full settings object. Persisted
per-user in MySQL.

---

## Agent (used by the desktop voice app)

When `AI_PROVIDER=gemini`, chat turns (web, Telegram, desktop) run through the
agent: Gemini may call registered tools on this PC before answering. The web
stream then also emits `{"type":"action","tool","status","summary"}` events, and
actions are stored as `tool` messages (`content` is JSON with the same fields).

### `POST /api/agent/command`
```json
{ "text": "open spotify", "conversation_id": 12, "channel": "voice" }
```
→ `{ "conversation_id": 12, "reply": "Spotify is open.", "actions": [{"tool":"open_application","status":"done","summary":"Opened Spotify"}], "error": false }`

`status` ∈ `done | failed | needs_confirmation | denied`.

### `POST /api/agent/voice` (multipart)
Fields: `audio` (WAV/OGG recording, ≤10 MB), optional `conversation_id`.
Transcribes with Gemini, then runs it like `/command`. Adds `"transcript"`; an
empty transcript (silence/noise) returns an empty reply and does nothing.

### `GET /api/agent/events?after=<id>&timeout=25`
Long-poll for reminders. Call with `after=-1` first to get the current `cursor`
without replaying old events; then pass the returned `cursor` each time.

### `GET /api/agent/tools`
`{ "enabled": true, "tools": [{name, description, input_schema, permission_level}] }`
