"""AI provider abstraction.

The application depends on `AIProvider`, never on a vendor SDK directly. Adding a
new provider means implementing this interface and registering it in `build_provider`.

Providers implemented:
  - MockProvider      : no API key; streams a deterministic development response.
  - AnthropicProvider : uses the `anthropic` SDK when AI_API_KEY is set.
  - OpenAIProvider    : uses the `openai` SDK when AI_API_KEY is set.
"""
from __future__ import annotations

import abc
import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.core.config import Settings
from app.core.exceptions import AIProviderError
from app.core.logging import get_logger

logger = get_logger("ai.provider")


@dataclass
class ChatMessage:
    role: str  # "user" | "assistant" | "system"
    content: str


class AIProvider(abc.ABC):
    """Contract every AI provider must satisfy."""

    name: str

    @abc.abstractmethod
    async def is_ready(self) -> bool:
        """Whether the provider is configured and usable right now."""

    @abc.abstractmethod
    async def stream_response(
        self, *, system: str, messages: list[ChatMessage]
    ) -> AsyncIterator[str]:
        """Yield response text chunks as they are produced."""
        raise NotImplementedError
        yield ""  # pragma: no cover  (makes this an async generator)

    async def generate_response(self, *, system: str, messages: list[ChatMessage]) -> str:
        """Non-streaming convenience: collect the stream into a single string."""
        parts: list[str] = []
        async for chunk in self.stream_response(system=system, messages=messages):
            parts.append(chunk)
        return "".join(parts)


class MockProvider(AIProvider):
    """Development provider. Honest about being a placeholder — it does not call
    any model. Enables running the full app (streaming, persistence, UI) with no
    API key. Health reports it as `mock`, never as a real model."""

    name = "mock"

    async def is_ready(self) -> bool:
        return True

    async def stream_response(
        self, *, system: str, messages: list[ChatMessage]
    ) -> AsyncIterator[str]:
        last_user = next(
            (m.content for m in reversed(messages) if m.role == "user"), ""
        )
        reply = (
            "I'm running in development (mock) mode, so this is a canned response "
            "rather than a real model answer. Configure AI_PROVIDER and AI_API_KEY "
            "to enable a live model.\n\n"
            f"You said: \"{last_user.strip()[:400]}\""
        )
        for token in reply.split(" "):
            await asyncio.sleep(0.02)
            yield token + " "


class AnthropicProvider(AIProvider):
    name = "anthropic"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                from anthropic import AsyncAnthropic
            except ImportError as exc:  # pragma: no cover
                raise AIProviderError("anthropic SDK is not installed") from exc
            self._client = AsyncAnthropic(api_key=self._settings.ai_api_key)
        return self._client

    async def is_ready(self) -> bool:
        return bool(self._settings.ai_api_key)

    async def stream_response(
        self, *, system: str, messages: list[ChatMessage]
    ) -> AsyncIterator[str]:
        if not self._settings.ai_api_key:
            raise AIProviderError("Anthropic API key is not configured")
        client = self._get_client()
        payload = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
        try:
            async with client.messages.stream(
                model=self._settings.ai_model,
                max_tokens=self._settings.ai_max_tokens,
                temperature=self._settings.ai_temperature,
                system=system,
                messages=payload,
            ) as stream:
                async for text in stream.text_stream:
                    yield text
        except Exception as exc:  # pragma: no cover - network dependent
            logger.error("Anthropic streaming failed", extra={"error_type": type(exc).__name__})
            raise AIProviderError("AI provider request failed") from exc


class OpenAIProvider(AIProvider):
    name = "openai"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                from openai import AsyncOpenAI
            except ImportError as exc:  # pragma: no cover
                raise AIProviderError("openai SDK is not installed") from exc
            self._client = AsyncOpenAI(api_key=self._settings.ai_api_key)
        return self._client

    async def is_ready(self) -> bool:
        return bool(self._settings.ai_api_key)

    async def stream_response(
        self, *, system: str, messages: list[ChatMessage]
    ) -> AsyncIterator[str]:
        if not self._settings.ai_api_key:
            raise AIProviderError("OpenAI API key is not configured")
        client = self._get_client()
        payload = [{"role": "system", "content": system}]
        payload += [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
        try:
            stream = await client.chat.completions.create(
                model=self._settings.ai_model,
                max_tokens=self._settings.ai_max_tokens,
                temperature=self._settings.ai_temperature,
                messages=payload,
                stream=True,
            )
            async for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta
        except Exception as exc:  # pragma: no cover - network dependent
            logger.error("OpenAI streaming failed", extra={"error_type": type(exc).__name__})
            raise AIProviderError("AI provider request failed") from exc


class GeminiProvider(AIProvider):
    """Google Gemini via the public REST API, with automatic model fallback.

    Uses `httpx` directly, so no extra SDK is required. The API key is sent in
    the `x-goog-api-key` header, never in the URL, so it cannot leak into logs.

    Resilience: Google regularly retires model names and individual models get
    overloaded (HTTP 503 "high demand", 429 quota, slow responses). Requests try
    the preferred model first and fall over to the next-best Flash model the key
    can use; a failing model is avoided for BAD_MODEL_SECONDS.
    """

    name = "gemini"
    BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
    _READY_TTL_SECONDS = 300
    BAD_MODEL_SECONDS = 1800
    MAX_ATTEMPTS = 4
    RETRYABLE_STATUS = {404, 429, 500, 502, 503, 504}

    def __init__(self, settings: Settings, *, transport=None) -> None:
        self._settings = settings
        self._transport = transport  # injectable for tests
        self._ready_cache: tuple[float, bool] | None = None
        configured = settings.ai_model.strip()
        # "auto" (or a non-Gemini name left over from another provider) means:
        # ask Google which models this key can use and rank the Flash models.
        self._pinned: str | None = (
            configured
            if configured and configured != "auto" and configured.startswith("gemini")
            else None
        )
        self._model: str | None = self._pinned  # model that last succeeded
        self._candidates: list[str] = [self._pinned] if self._pinned else []
        self._listed = False
        # Failures are tracked per (model, kind): a search-quota error must never
        # stop normal chat from using that model.
        self._bad_until: dict[tuple[str, str], float] = {}
        self._ready_lock: asyncio.Lock | None = None

    @property
    def model_name(self) -> str:
        return self._model or "auto"

    # ------------------------------------------------------------ model choice

    @staticmethod
    def _rank_models(models: list[dict]) -> list[str]:
        """Stable Flash models newest-first, then stable Flash-Lite newest-first."""
        import re

        full: list[tuple[tuple[int, ...], str]] = []
        lite: list[tuple[tuple[int, ...], str]] = []
        for m in models:
            name = m.get("name", "").removeprefix("models/")
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            # Exact pattern: skips previews, experiments, dated, image/tts/live variants.
            match = re.fullmatch(r"gemini-(\d+(?:\.\d+)*)-flash(-lite)?", name)
            if not match:
                continue
            version = tuple(int(x) for x in match.group(1).split("."))
            (lite if match.group(2) else full).append((version, name))
        return [n for _, n in sorted(full, reverse=True)] + [n for _, n in sorted(lite, reverse=True)]

    @classmethod
    def _pick_flash(cls, models: list[dict]) -> str | None:
        """Newest stable (non-lite) Flash model, or None."""
        ranked = [m for m in cls._rank_models(models) if not m.endswith("-lite")]
        return ranked[0] if ranked else None

    async def _list_models(self, client) -> None:
        """Add every usable Flash model to the candidate list (once)."""
        self._listed = True
        resp = await client.get("/models", params={"pageSize": 1000})
        if resp.status_code != 200:
            raise AIProviderError(f"Gemini model list failed (HTTP {resp.status_code})")
        for name in self._rank_models(resp.json().get("models", [])):
            if name not in self._candidates:
                self._candidates.append(name)
        if not self._candidates:
            raise AIProviderError("No usable Gemini Flash model found for this API key")

    async def _next_model(self, client, tried: list[str], prefer_lite: bool, kind: str = "chat") -> str:
        if not self._candidates and not self._listed:
            await self._list_models(client)
        now = time.monotonic()
        while True:
            pool = [m for m in self._candidates if m not in tried]
            if prefer_lite:
                pool.sort(key=lambda m: not m.endswith("-lite"))  # lite first, order kept
            healthy = [m for m in pool if self._bad_until.get((m, kind), 0) <= now]
            choice = (healthy or pool or [None])[0]
            if choice and len(tried) < self.MAX_ATTEMPTS:
                return choice
            if not self._listed:  # pinned model failed: discover fallbacks
                await self._list_models(client)
                continue
            raise AIProviderError(
                "Gemini is busy right now (all models unavailable). Please try again shortly."
            )

    def _mark_bad(self, model: str, why: str, kind: str = "chat") -> None:
        if kind == "probe":  # health checks never blacklist a model
            return
        self._bad_until[(model, kind)] = time.monotonic() + self.BAD_MODEL_SECONDS
        if self._model == model and kind == "chat":
            self._model = None
        logger.warning("Gemini model %s unavailable for %s (%s); trying another", model, kind, why)

    async def _resolve_model(self, client) -> str:
        """The model a request would use right now."""
        return await self._next_model(client, [], prefer_lite=False)

    def _client(self, timeout: float = 120.0):
        import httpx

        return httpx.AsyncClient(
            base_url=self.BASE_URL,
            headers={"x-goog-api-key": self._settings.ai_api_key},
            timeout=httpx.Timeout(timeout, connect=10.0),
            transport=self._transport,
        )

    @staticmethod
    def _error_detail(resp) -> str:
        try:  # Google's error message never contains our key; useful for debugging
            return resp.json().get("error", {}).get("message", "")[:300]
        except ValueError:
            return ""

    # ------------------------------------------------------------------ calls

    async def is_ready(self) -> bool:
        """Real check: a tiny request must succeed on some model with this key.
        Cached for a few minutes so health polling stays cheap."""
        if not self._settings.ai_api_key:
            return False
        if self._ready_lock is None:
            self._ready_lock = asyncio.Lock()
        async with self._ready_lock:  # one probe at a time; others reuse its result
            now = time.monotonic()
            if self._ready_cache and now - self._ready_cache[0] < self._READY_TTL_SECONDS:
                return self._ready_cache[1]
            ok = await self._probe()
            self._ready_cache = (time.monotonic(), ok)
            return ok

    async def _probe(self) -> bool:
        try:
            await self.generate_content(
                {"contents": [{"role": "user", "parts": [{"text": "ping"}]}]},
                timeout=15.0, prefer_lite=True, kind="probe",
            )
            ok = True
        except AIProviderError as exc:
            logger.warning("Gemini readiness check failed: %s", exc)
            ok = False
        except Exception as exc:  # noqa: BLE001
            logger.warning("Gemini unreachable", extra={"error_type": type(exc).__name__})
            ok = False
        return ok

    async def generate_content(
        self, payload: dict, *, timeout: float = 20.0, prefer_lite: bool = False,
        kind: str = "chat", max_attempts: int | None = None,
    ) -> dict:
        """One non-streaming generateContent call, with model fallback.

        `timeout` applies per attempt. `prefer_lite` tries the fast Flash-Lite
        models first (good for transcription and health checks). `kind` scopes
        failure tracking ("chat", "search", "probe"...).
        """
        import httpx

        if not self._settings.ai_api_key:
            raise AIProviderError("Gemini API key is not configured")
        tried: list[str] = []
        try:
            async with self._client(timeout=timeout) as client:
                while True:
                    if max_attempts is not None and len(tried) >= max_attempts:
                        raise AIProviderError(f"Gemini {kind} unavailable")
                    model = await self._next_model(client, tried, prefer_lite, kind)
                    tried.append(model)
                    started_at = time.monotonic()
                    try:
                        resp = await client.post(f"/models/{model}:generateContent", json=payload)
                        logger.info("Gemini %s %s -> HTTP %s in %.1fs", kind, model,
                                    resp.status_code, time.monotonic() - started_at)
                    except httpx.TimeoutException:
                        self._mark_bad(model, "timeout", kind)
                        continue
                    if resp.status_code in self.RETRYABLE_STATUS:
                        self._mark_bad(model, f"HTTP {resp.status_code} {self._error_detail(resp)[:80]}", kind)
                        continue
                    if resp.status_code != 200:
                        logger.error("Gemini rejected request: HTTP %s %s",
                                     resp.status_code, self._error_detail(resp))
                        raise AIProviderError(f"Gemini returned HTTP {resp.status_code}")
                    if kind == "chat" and (not prefer_lite or self._model is None):
                        self._model = model
                    return resp.json()
        except AIProviderError:
            raise
        except Exception as exc:
            logger.error("Gemini request failed", extra={"error_type": type(exc).__name__})
            raise AIProviderError("AI provider request failed") from exc

    def _payload(self, system: str, messages: list[ChatMessage]) -> dict:
        contents = [
            {
                # Gemini calls the assistant role "model".
                "role": "model" if m.role == "assistant" else "user",
                "parts": [{"text": m.content}],
            }
            for m in messages
            if m.role in ("user", "assistant")
        ]
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": self._settings.ai_max_tokens,
                "temperature": self._settings.ai_temperature,
            },
        }

    async def stream_response(
        self, *, system: str, messages: list[ChatMessage]
    ) -> AsyncIterator[str]:
        import json

        import httpx

        if not self._settings.ai_api_key:
            raise AIProviderError("Gemini API key is not configured")
        tried: list[str] = []
        try:
            async with self._client(timeout=60.0) as client:
                while True:
                    model = await self._next_model(client, tried, prefer_lite=False)
                    tried.append(model)
                    started = False
                    try:
                        async with client.stream(
                            "POST", f"/models/{model}:streamGenerateContent",
                            params={"alt": "sse"}, json=self._payload(system, messages),
                        ) as resp:
                            if resp.status_code in self.RETRYABLE_STATUS:
                                await resp.aread()
                                self._mark_bad(model, f"HTTP {resp.status_code}")
                                continue
                            if resp.status_code != 200:
                                await resp.aread()
                                logger.error("Gemini rejected request: HTTP %s %s",
                                             resp.status_code, self._error_detail(resp))
                                raise AIProviderError(f"Gemini returned HTTP {resp.status_code}")
                            self._model = model
                            async for line in resp.aiter_lines():
                                if not line.startswith("data:"):
                                    continue
                                data = json.loads(line[5:].strip())
                                for cand in data.get("candidates", []):
                                    for part in cand.get("content", {}).get("parts", []):
                                        # Skip internal "thought" parts: never expose reasoning.
                                        if part.get("thought"):
                                            continue
                                        text = part.get("text")
                                        if text:
                                            started = True
                                            yield text
                            return
                    except httpx.TimeoutException:
                        if started:  # can't switch models mid-answer
                            raise AIProviderError("Gemini stopped responding") from None
                        self._mark_bad(model, "timeout")
        except AIProviderError:
            raise
        except Exception as exc:
            logger.error("Gemini streaming failed", extra={"error_type": type(exc).__name__})
            raise AIProviderError("AI provider request failed") from exc


def build_provider(settings: Settings) -> AIProvider:
    """Factory selecting the provider named by configuration."""
    provider = settings.ai_provider
    if provider == "gemini":
        return GeminiProvider(settings)
    if provider == "anthropic":
        return AnthropicProvider(settings)
    if provider == "openai":
        return OpenAIProvider(settings)
    return MockProvider()
