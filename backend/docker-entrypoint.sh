#!/usr/bin/env bash
# Wait for MySQL to accept connections, apply migrations, then launch the API.
set -e

echo "Waiting for the database to become available..."
python - <<'PY'
import asyncio, os, sys, time
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

url = os.environ.get("DATABASE_URL", "")
async def wait():
    for attempt in range(60):
        try:
            engine = create_async_engine(url)
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            await engine.dispose()
            print("Database is ready.")
            return
        except Exception as exc:
            print(f"  ...not ready yet ({type(exc).__name__}); retrying")
            time.sleep(2)
    print("Database did not become ready in time.", file=sys.stderr)
    sys.exit(1)
asyncio.run(wait())
PY

echo "Applying database migrations..."
alembic upgrade head

echo "Starting API server..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
