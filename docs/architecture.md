# Architecture

## Goals

Phase 1 is a **foundation**. The priority is a small, reliable, secure, and
well-layered system that can grow into voice, memory, computer control, browser
automation, vision, and automation **without a rewrite**. Every design choice
below serves future extensibility.

## Layers

```
┌────────────────────────────────────────────────────────────┐
│ Frontend (React/TS/Vite/Tailwind)                          │
│   pages → components → stores (Zustand) → services (fetch) │
└───────────────┬────────────────────────────────────────────┘
                │  REST + SSE over /api
┌───────────────▼────────────────────────────────────────────┐
│ API (FastAPI routers)  — thin; validation + orchestration  │
├────────────────────────────────────────────────────────────┤
│ Services  — ConversationService, SettingsService, Health   │
├────────────────────────────────────────────────────────────┤
│ Domain    — AIService → AIProvider   ContextManager        │
│             MemoryService  ToolRegistry/PermissionManager  │
├────────────────────────────────────────────────────────────┤
│ Repositories — data access, always user-scoped, paginated  │
├────────────────────────────────────────────────────────────┤
│ Database  — SQLAlchemy 2.x async → MySQL 8  (Alembic)      │
└────────────────────────────────────────────────────────────┘
```

Each layer depends only on the one below it. Routers never touch the ORM
directly; services never build SQL; the app never imports a vendor AI SDK
outside `app/ai/provider.py`.

## Key seams (extension points)

| Seam | Today | Future |
|------|-------|--------|
| `AIProvider` | mock / anthropic / openai | Gemini, local models |
| `ContextManager` | recent messages window | + summary, memories, preferences, tools |
| `ToolRegistry` | empty | computer / browser / vision / personal tools |
| `PermissionManager` | risk taxonomy + gate | confirmation UX, audit-logged execution |
| `MemoryService` | relational store + keyword search | embeddings / semantic retrieval |
| `get_current_user_id` | single dev user | token-based multi-user auth |

Because callers depend on these interfaces, adding a capability means
implementing an interface and registering it — not editing the pipeline.

## Chat flow

```
User → React → POST /api/chat/stream
     → ConversationService.prepare_user_turn()   (persist + commit user msg)
     → ContextManager.build()                    (bounded recent-message window)
     → AIService.stream_reply() → AIProvider.stream_response()
     → SSE events: meta → [title] → chunk* → done | error
     → assistant message persisted on completion
```

The user message is committed **before** streaming starts, so a mid-stream
disconnect never loses it. On the first turn only, a short title is generated.
Client "Stop" aborts the fetch; the server detects the disconnect and stops.

## Data model

```
users ──┬── conversations ── messages
        ├── memories
        ├── user_preferences
        ├── tool_permissions
        └── audit_logs
```

Foreign keys use `ON DELETE CASCADE`. Indexes exist on `user_id`,
`conversation_id`, and the `(user_id, updated_at)` / `(conversation_id, id)`
composites that back the sidebar and message pagination.

## Streaming: why SSE

Phase 1 uses **Server-Sent Events** — one-way server→client streaming is exactly
what token streaming needs, it works over plain HTTP, and it is simpler and more
proxy-friendly than WebSockets. WebSockets remain an option later for
bidirectional features (e.g. live voice).

## Security posture

- Configuration and secrets only via environment (`pydantic-settings`).
- Passwords hashed (bcrypt); never serialized in any schema.
- CORS limited to an explicit origin list.
- Structured logs and `audit_logs` exclude secrets by construction.
- The AI has no direct system access; all future tool calls pass through the
  permission gate and are recorded.
