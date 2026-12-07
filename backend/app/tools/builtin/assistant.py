"""Personal-assistant tools: reminders/timers, memory, looking at the screen."""
from __future__ import annotations

import asyncio
import base64
import io
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select

from app.agent.notifications import hub
from app.core.logging import get_logger
from app.database.models.memory import Memory, MemoryType
from app.database.models.tool_permission import PermissionLevel
from app.tools.base import Tool, ToolContext, ToolResult

logger = get_logger("tools.assistant")


# ------------------------------------------------------------------ reminders


class ReminderTool(Tool):
    name = "set_reminder"
    quick_reply = True
    description = (
        "Set a timer or reminder. Give EITHER 'in_minutes' (e.g. 10 for 'in ten "
        "minutes', 0.5 for 30 seconds) OR 'at_time' as 24-hour HH:MM local time. "
        "JARVIS will announce the message when it is due (out loud on the PC, and on "
        "Telegram if enabled). Reminders are lost if JARVIS is restarted."
    )
    permission_level = PermissionLevel.safe

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "What to remind about"},
                "in_minutes": {"type": "number", "description": "Delay in minutes"},
                "at_time": {"type": "string", "description": "Local time HH:MM (24h)"},
            },
            "required": ["message"],
        }

    async def execute(self, ctx: ToolContext, message: str = "", in_minutes: float | None = None,
                      at_time: str | None = None, **_: Any) -> ToolResult:
        now = datetime.now()
        if in_minutes is not None:
            if not 0 < float(in_minutes) <= 7 * 24 * 60:
                return ToolResult(False, "Reminder delay must be between now and one week")
            due = now + timedelta(minutes=float(in_minutes))
        elif at_time:
            try:
                hh, mm = (int(x) for x in at_time.strip().split(":")[:2])
                due = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            except ValueError:
                return ToolResult(False, f"Couldn't understand the time {at_time}")
            if due <= now:
                due += timedelta(days=1)
        else:
            return ToolResult(False, "Need either in_minutes or at_time")

        text = message.strip() or "Your timer is done."
        delay = (due - now).total_seconds()

        async def fire() -> None:
            await asyncio.sleep(delay)
            await hub.publish("reminder", f"Reminder: {text}")

        hub.spawn(fire())
        when = due.strftime("%H:%M") if delay > 90 else f"{round(delay)} seconds"
        return ToolResult(True, f"Reminder set for {when}", {"due_local": due.strftime("%Y-%m-%d %H:%M:%S")})


# --------------------------------------------------------------------- memory


async def load_memories(ctx: ToolContext, limit: int = 30) -> list[str]:
    """Saved facts to include in the system prompt (most important first)."""
    if ctx.session_factory is None:
        return []
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Memory).where(Memory.user_id == ctx.user_id)
            .order_by(Memory.importance.desc(), Memory.updated_at.desc()).limit(limit)
        )).scalars().all()
    return [m.content for m in rows]


class RememberTool(Tool):
    name = "remember"
    quick_reply = True
    description = (
        "Save a fact about the user for future conversations, ONLY when they ask you "
        "to remember something (e.g. 'remember that my sister's birthday is 3 May')."
    )
    permission_level = PermissionLevel.safe

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "fact": {"type": "string", "description": "The fact, written in third person"},
                "kind": {"type": "string", "enum": [t.value for t in MemoryType]},
            },
            "required": ["fact"],
        }

    async def execute(self, ctx: ToolContext, fact: str = "", kind: str = "fact", **_: Any) -> ToolResult:
        if not fact.strip() or ctx.session_factory is None:
            return ToolResult(False, "Nothing to remember")
        try:
            memory_type = MemoryType(kind)
        except ValueError:
            memory_type = MemoryType.fact
        async with ctx.session_factory() as session:
            session.add(Memory(user_id=ctx.user_id, content=fact.strip()[:2000],
                               memory_type=memory_type, importance=3))
            await session.commit()
        return ToolResult(True, "Saved to memory")


class ForgetTool(Tool):
    name = "forget"
    quick_reply = True
    description = "Delete saved memories that contain the given words (when the user asks you to forget something)."
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"about": {"type": "string", "description": "Words identifying the memory"}},
            "required": ["about"],
        }

    async def execute(self, ctx: ToolContext, about: str = "", **_: Any) -> ToolResult:
        if len(about.strip()) < 3 or ctx.session_factory is None:
            return ToolResult(False, "Please say more precisely what to forget")
        async with ctx.session_factory() as session:
            result = await session.execute(
                delete(Memory).where(Memory.user_id == ctx.user_id,
                                     Memory.content.ilike(f"%{about.strip()}%"))
            )
            await session.commit()
        count = result.rowcount or 0
        return ToolResult(count > 0, f"Forgot {count} memor{'y' if count == 1 else 'ies'}"
                          if count else "No matching memory found")


# --------------------------------------------------------------------- vision


class LookAtScreenTool(Tool):
    name = "look_at_screen"
    description = (
        "Look at what is currently on the user's screen and answer a question about "
        "it (e.g. 'what's this error?', 'summarise this page', 'what am I looking at?'). "
        "Note: sends a screenshot to Google Gemini for analysis."
    )
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"question": {"type": "string", "description": "What to find out"}},
            "required": ["question"],
        }

    async def execute(self, ctx: ToolContext, question: str = "", **_: Any) -> ToolResult:
        if ctx.gemini is None:
            return ToolResult(False, "Screen analysis needs the Gemini provider")
        from app.tools.builtin.system import grab_screen

        def capture() -> str:
            image = grab_screen().convert("RGB")
            image.thumbnail((1920, 1920))
            buf = io.BytesIO()
            image.save(buf, format="JPEG", quality=80)
            return base64.b64encode(buf.getvalue()).decode()

        b64 = await asyncio.to_thread(capture)
        data = await ctx.gemini.generate_content({
            "contents": [{"role": "user", "parts": [
                {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
                {"text": question or "Describe what is on this screen."},
            ]}],
            "systemInstruction": {"parts": [{"text": (
                "You are looking at a screenshot of the user's Windows desktop. Answer "
                "their question about it precisely and briefly. Never read out passwords "
                "or other secrets that happen to be visible."
            )}]},
        })
        cand = (data.get("candidates") or [{}])[0]
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", [])
                       if not p.get("thought")).strip()
        if not text:
            return ToolResult(False, "Couldn't analyse the screen")
        return ToolResult(True, "Looked at the screen", {"observation": text})


class SleepTool(Tool):
    name = "go_to_sleep"
    description = (
        "Put JARVIS to sleep: the on-screen core disappears until the user wakes it again "
        "(double clap, 'wake up buddy' or 'Hey Jarvis'). Use when the user says 'go to "
        "sleep', 'that's all', 'goodbye', 'take a break' or similar."
    )
    permission_level = PermissionLevel.safe
    quick_reply = True

    async def execute(self, ctx: ToolContext, **_: Any) -> ToolResult:
        await hub.publish("hud", "sleep")
        return ToolResult(True, "Going to sleep")
