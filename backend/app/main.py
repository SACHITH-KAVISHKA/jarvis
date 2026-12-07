"""JARVIS FastAPI application entrypoint."""
from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import agent as agent_api, chat, conversations, health, settings as settings_api
from app.core.config import settings
from app.core.exceptions import AppError, error_envelope
from app.core.logging import configure_logging, get_logger, request_id_var

configure_logging()
logger = get_logger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "Starting %s v%s (env=%s, ai_provider=%s)",
        settings.app_name,
        settings.app_version,
        settings.environment,
        settings.ai_provider,
    )
    bot_task = None
    app.state.telegram_bot = None
    if settings.telegram_bot_token:
        from app.api.dependencies import get_ai_service
        from app.database.database import SessionFactory
        from app.integrations.telegram.bot import TelegramBot

        if not settings.telegram_allowed_ids:
            logger.warning(
                "Telegram enabled but TELEGRAM_ALLOWED_CHAT_IDS is empty: the bot "
                "will refuse everyone and reply with their chat ID."
            )
        bot = TelegramBot(
            settings=settings, session_factory=SessionFactory, ai_service=get_ai_service()
        )
        app.state.telegram_bot = bot
        bot_task = asyncio.create_task(bot.run(), name="telegram-bot")
        from app.agent.notifications import hub

        hub.subscribe(bot.notify)  # reminders also arrive on your phone
    else:
        logger.info("Telegram disabled (TELEGRAM_BOT_TOKEN not set)")
    yield
    if bot_task is not None:
        bot_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await bot_task
        await app.state.telegram_bot.close()
    from app.database.database import engine

    await engine.dispose()
    logger.info("Shutdown complete")


app = FastAPI(
    title=f"{settings.app_name} API",
    version=settings.app_version,
    lifespan=lifespan,
)

# ---- CORS: explicit origins only, never a bare wildcard ----
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Bind a request id and emit one structured access log per request."""
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    token = request_id_var.set(request_id)
    start = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        latency_ms = round((time.perf_counter() - start) * 1000, 1)
        logger.info(
            "request",
            extra={
                "endpoint": request.url.path,
                "method": request.method,
                "status_code": status_code,
                "latency_ms": latency_ms,
            },
        )
        request_id_var.reset(token)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=error_envelope(exc.error_code, exc.message, exc.details or None),
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=error_envelope("validation_error", "Request validation failed",
                               {"errors": exc.errors()}),
    )


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    # Log the full error server-side; return a generic message (no stack trace).
    logger.exception("Unhandled error", extra={"error_type": type(exc).__name__})
    return JSONResponse(
        status_code=500,
        content=error_envelope("internal_error", "An unexpected error occurred."),
    )


# ---- Routers ----
api = "/api"
app.include_router(health.router, prefix=api)
app.include_router(conversations.router, prefix=api)
app.include_router(chat.router, prefix=api)
app.include_router(settings_api.router, prefix=api)
app.include_router(agent_api.router, prefix=api)


@app.get("/")
async def root() -> dict:
    return {"name": settings.app_name, "version": settings.app_version, "docs": "/docs"}
