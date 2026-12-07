# Development Guide

## Prerequisites

- Python 3.11+ (3.10 works), Node.js 20+, MySQL 8+ (or Docker).

## Backend

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example .env            # edit DATABASE_URL, AI_*, SECRET_KEY
alembic upgrade head
uvicorn app.main:app --reload
```

- API: http://127.0.0.1:8000 · Docs: `/docs`.
- Change models under `app/database/models/`, then
  `alembic revision --autogenerate -m "…"` and `alembic upgrade head`.

### Backend layout conventions

- **Routers** (`app/api`): validation + orchestration only. No SQL.
- **Services** (`app/services`, `app/ai`, `app/memory`): business logic.
- **Repositories** (`app/database/repositories`, `app/memory/repository.py`):
  data access, always scoped by `user_id`, always paginated.
- **Schemas** (`app/schemas`): the only shapes crossing the API boundary.
- Never import a vendor AI SDK outside `app/ai/provider.py`.

### Running backend tests

```bash
cd backend
pytest              # 31 tests
pytest -k chat -v   # a subset
```

Tests use an in-memory async SQLite harness (fast, isolated). The application
database is always MySQL.

## Frontend

```bash
cd frontend
npm install
npm run dev         # http://127.0.0.1:5173, proxies /api → :8000
npm run build       # typecheck + production build
npm test            # 13 tests (Vitest)
```

### Frontend layout conventions

- **services/** — `api.ts` (REST) and `chat.ts` (SSE parsing). All network here.
- **store/** — Zustand stores (`useChatStore`, `useSettingsStore`) + `ThemeProvider`.
- **components/** — grouped by area (chat, sidebar, layout, settings, status, common).
- **pages/** — route-level composition only.

## Configuration & environments

`ENVIRONMENT` ∈ `development | testing | production`. Nothing is hard-coded:
URLs, ports, DB and AI credentials all come from the environment. In production,
set a strong `SECRET_KEY`, a restricted `CORS_ORIGINS`, and `LOG_JSON=true`.

## Coding standards

- Small, single-responsibility modules; clear names; type hints / TS strict mode.
- No god classes/components, no duplicated logic, no secrets in code or logs.
- Prefer extending an existing interface over adding a new dependency.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `Access denied` on DB | Check `DATABASE_URL` user/password and that MySQL is running. |
| `aiomysql` ping error | Ensure SQLAlchemy ≥ 2.0.41 (see `requirements.txt`). |
| Frontend can't reach API | Backend must run on :8000; Vite proxies `/api`. |
| AI shows `not_configured` | Set `AI_PROVIDER` and `AI_API_KEY`, or use `mock`. |
