"""The JARVIS agent: Gemini function calling over the tool registry.

Flow per user request (one "turn"):

    user text -> Gemini (with tool declarations)
              -> functionCall(s)? -> permission check -> execute -> audit log
              -> functionResponse(s) back to Gemini -> ... (max MAX_STEPS)
              -> final text answer

Safety:
- Only registered tools can run; there is no free-form command execution.
- CONFIRMATION_REQUIRED / HIGH_RISK tools are never executed inside the loop.
  The model is told to ask the user; the pending action is stored and executed
  only if the user's NEXT message is a clear "yes" (checked by code, not by the
  model, so the model cannot confirm on the user's behalf).
- Every execution attempt is written to audit_logs (arguments truncated).

Gemini 3+ attaches `thoughtSignature`s to function-call parts and rejects the
next request unless the model's content is sent back exactly as received, so
model turns are appended to `contents` verbatim.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from app.ai.provider import ChatMessage, GeminiProvider
from app.core.config import Settings
from app.core.logging import get_logger
from app.database.models.audit_log import AuditLog
from app.database.models.tool_permission import PermissionLevel, ToolPermission
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.permissions import PermissionManager
from app.tools.registry import ToolRegistry

logger = get_logger("agent")

TOOL_TIMEOUT_SECONDS = 45
CONFIRM_TTL_SECONDS = 120


@dataclass
class ActionRecord:
    tool: str
    args: dict[str, Any]
    status: str  # done | failed | needs_confirmation | denied
    summary: str

    @property
    def success(self) -> bool:
        return self.status == "done"

    def to_event(self) -> dict[str, Any]:
        return {"type": "action", "tool": self.tool, "status": self.status, "summary": self.summary}


@dataclass
class PendingAction:
    tool: str
    args: dict[str, Any]
    prompt: str
    expires_at: float


@dataclass
class AgentResult:
    text: str
    actions: list[ActionRecord] = field(default_factory=list)
    pending: PendingAction | None = None


def _clip(args: dict[str, Any]) -> dict[str, Any]:
    return {k: (v[:200] if isinstance(v, str) else v) for k, v in args.items()}


def _text_of(content: dict[str, Any]) -> str:
    return "".join(
        p.get("text", "") for p in content.get("parts", []) if p.get("text") and not p.get("thought")
    ).strip()


class Agent:
    MAX_STEPS = 6
    MAX_ACTIONS = 8  # tool executions per user request

    def __init__(
        self,
        *,
        gemini: GeminiProvider,
        registry: ToolRegistry,
        settings: Settings,
        permissions: PermissionManager | None = None,
    ) -> None:
        self.gemini = gemini
        self.registry = registry
        self.settings = settings
        self.permissions = permissions or PermissionManager()

    # ------------------------------------------------------------- main loop

    async def run(self, *, system: str, messages: list[ChatMessage], ctx: ToolContext) -> AgentResult:
        contents: list[dict[str, Any]] = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
            if m.role in ("user", "assistant") and m.content
        ]
        actions: list[ActionRecord] = []
        pending: PendingAction | None = None
        failed: set[str] = set()  # calls that already failed this turn

        for _step in range(self.MAX_STEPS):
            data = await self.gemini.generate_content({
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": contents,
                "tools": self.registry.gemini_tools(),
                "generationConfig": {
                    "maxOutputTokens": self.settings.ai_max_tokens,
                    "temperature": self.settings.ai_temperature,
                },
            })
            cand = (data.get("candidates") or [{}])[0]
            content = cand.get("content") or {"role": "model", "parts": []}
            content.setdefault("role", "model")
            calls = [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]

            if not calls:
                text = _text_of(content)
                if not text:
                    reason = cand.get("finishReason", "")
                    logger.warning("Empty model answer (finishReason=%s)", reason)
                    text = pending.prompt if pending else (
                        "Done." if actions and all(a.success for a in actions)
                        else "Sorry, I couldn't work that out. Could you rephrase?"
                    )
                return AgentResult(text=text, actions=actions, pending=pending)

            contents.append(content)  # verbatim: keeps thought signatures intact
            responses: list[dict[str, Any]] = []
            step_start = len(actions)
            for call in calls:
                name = call.get("name", "")
                args = call.get("args") or {}
                key = f"{name}:{json.dumps(args, sort_keys=True, default=str)}"
                if key in failed or len(actions) >= self.MAX_ACTIONS:
                    # Don't hammer a failing (or runaway) action within one turn.
                    responses.append({"functionResponse": {"name": name, "response": {
                        "success": False,
                        "error": "Not retried: this already failed (or too many actions this turn). "
                                 "Tell the user plainly what didn't work.",
                    }}})
                    continue
                record, payload, maybe_pending = await self._handle_call(name, args, ctx)
                actions.append(record)
                if record.status == "failed":
                    failed.add(key)
                if maybe_pending:
                    pending = maybe_pending
                responses.append({"functionResponse": {"name": name, "response": payload}})
            contents.append({"role": "user", "parts": responses})

            # Simple actions that all succeeded: answer directly (faster for voice).
            step_actions = actions[step_start:]
            if (
                step_actions and len(step_actions) == len(calls) and pending is None
                and all(a.success for a in step_actions)
                and all(getattr(self.registry.get(a.tool), "quick_reply", False) for a in step_actions)
            ):
                return AgentResult(text=self._quick_text(step_actions, ctx), actions=actions)

        logger.warning("Agent hit the step limit")
        return AgentResult(
            text="I've done what I could, but that took more steps than I'm allowed.",
            actions=actions,
            pending=pending,
        )

    @staticmethod
    def _quick_text(step_actions: list[ActionRecord], ctx: ToolContext) -> str:
        summaries = [a.summary.rstrip(".") for a in step_actions]
        text = summaries[0] if len(summaries) == 1 else ", ".join(summaries[:-1]) + " and " + summaries[-1]
        address = ctx.settings.address_as.strip()
        return f"{text}, {address}." if address else f"{text}."

    async def _handle_call(
        self, name: str, args: dict[str, Any], ctx: ToolContext
    ) -> tuple[ActionRecord, dict[str, Any], PendingAction | None]:
        tool = self.registry.get(name)
        if tool is None:
            record = ActionRecord(name, args, "failed", f"Unknown action {name}")
            return record, {"success": False, "error": "No such function."}, None

        enabled = await self._is_enabled(ctx, tool)
        decision = self.permissions.evaluate(
            level=tool.permission_level, enabled=enabled, user_confirmed=False
        )
        if not decision.allowed and decision.requires_confirmation and enabled:
            prompt = tool.confirmation_prompt(**args)
            pending = PendingAction(name, args, prompt, time.monotonic() + CONFIRM_TTL_SECONDS)
            record = ActionRecord(name, args, "needs_confirmation", prompt)
            await self._audit(ctx, name, "awaiting_confirmation", args, prompt)
            return record, {
                "status": "awaiting_user_confirmation",
                "instruction": (
                    "NOT executed. Ask the user exactly this and wait for their answer: "
                    f"{prompt} Do not say it has been done."
                ),
            }, pending
        if not decision.allowed:
            record = ActionRecord(name, args, "denied", f"{name} is disabled")
            await self._audit(ctx, name, "denied", args, decision.reason)
            return record, {"success": False, "error": f"Not permitted: {decision.reason}"}, None

        record, result = await self.execute(tool, args, ctx)
        return record, result.for_model(), None

    # -------------------------------------------------------------- execution

    async def execute(self, tool: Tool, args: dict[str, Any], ctx: ToolContext) -> tuple[ActionRecord, ToolResult]:
        """Run one tool with a timeout; never raises."""
        try:
            result = await asyncio.wait_for(tool.execute(ctx, **args), TOOL_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            result = ToolResult(False, f"{tool.name} timed out")
        except TypeError as exc:  # model sent arguments the tool doesn't take
            logger.warning("Bad arguments for %s: %s", tool.name, exc)
            result = ToolResult(False, "Invalid arguments", {"error": "invalid arguments"})
        except Exception as exc:  # noqa: BLE001 - a tool bug must not kill the turn
            logger.exception("Tool %s crashed", tool.name)
            result = ToolResult(False, f"{tool.name} failed ({type(exc).__name__})")
        status = "done" if result.success else "failed"
        await self._audit(ctx, tool.name, status, args, result.summary)
        logger.info("Tool %s -> %s: %s", tool.name, status, result.summary)
        return ActionRecord(tool.name, args, status, result.summary), result

    async def _is_enabled(self, ctx: ToolContext, tool: Tool) -> bool:
        """Per-user switch from tool_permissions; tools are enabled by default."""
        if ctx.session_factory is None:
            return True
        async with ctx.session_factory() as session:
            row = (await session.execute(
                select(ToolPermission).where(
                    ToolPermission.user_id == ctx.user_id, ToolPermission.tool_name == tool.name
                )
            )).scalar_one_or_none()
        return True if row is None else bool(row.enabled)

    async def _audit(self, ctx: ToolContext, tool: str, status: str,
                     args: dict[str, Any], note: str) -> None:
        if ctx.session_factory is None:
            return
        try:
            async with ctx.session_factory() as session:
                session.add(AuditLog(
                    user_id=ctx.user_id,
                    action="tool_execute",
                    tool_name=tool,
                    status=status,
                    audit_metadata=json.dumps(
                        {"args": _clip(args), "note": note[:300], "channel": ctx.channel},
                        default=str,
                    ),
                ))
                await session.commit()
        except Exception:  # noqa: BLE001 - auditing must not break the action
            logger.exception("Failed to write audit log")


# ------------------------------------------------------------ confirmations

# A confirmation must be the WHOLE reply ("yes", "yes please", "do it, jarvis"),
# so "ok, play some music" can never confirm a pending shutdown.
_AFFIRM = r"(yes|yeah|yep|yup|sure|confirm(ed)?|do it|go ahead|please do|proceed|affirmative|ok(ay)?|correct)"
_YES = re.compile(
    rf"^\W*{_AFFIRM}(\W+({_AFFIRM}|please|now|sir|ma'?am|jarvis|thanks|thank you))*\W*$",
    re.I,
)
_NO = re.compile(r"^\W*(no|nope|nah|cancel|stop|don'?t|do not|never ?mind|abort|negative)\b", re.I)


def is_yes(text: str) -> bool:
    return bool(_YES.match(text.strip()))


def is_no(text: str) -> bool:
    return bool(_NO.match(text))


class AgentService:
    """Runs the agent and owns pending confirmations per conversation."""

    def __init__(self, agent: Agent) -> None:
        self.agent = agent
        self._pending: dict[int, PendingAction] = {}

    def has_pending(self, conversation_id: int) -> bool:
        p = self._pending.get(conversation_id)
        return bool(p and p.expires_at > time.monotonic())

    async def handle(
        self,
        *,
        conversation_id: int,
        user_text: str,
        system: str,
        messages: list[ChatMessage],
        ctx: ToolContext,
    ) -> AgentResult:
        pending = self._pending.pop(conversation_id, None)
        if pending and pending.expires_at > time.monotonic():
            if is_yes(user_text):
                tool = self.agent.registry.get(pending.tool)
                if tool is None:  # pragma: no cover - registry changed at runtime
                    return AgentResult("That action is no longer available.")
                record, result = await self.agent.execute(tool, pending.args, ctx)
                text = f"{result.summary}." if result.success else f"Sorry, that failed: {result.summary}."
                return AgentResult(text=text, actions=[record])
            if is_no(user_text):
                return AgentResult(text="Understood, I won't do that.")
            # Anything else: drop the pending action and treat as a new request.

        result = await self.agent.run(system=system, messages=messages, ctx=ctx)
        if result.pending:
            self._pending[conversation_id] = result.pending
        return result
