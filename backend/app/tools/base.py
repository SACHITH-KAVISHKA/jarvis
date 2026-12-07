"""Tool abstraction.

A Tool is one concrete capability JARVIS can perform on this PC (open an app,
change the volume, search the web, ...). Every tool declares its risk level and
every execution goes through PermissionManager and is recorded in audit_logs.

Rules for tool authors:
- Never expose arbitrary shell/command execution.
- Validate arguments; never trust model-generated input.
- Return a ToolResult; never raise for expected failures.
- Keep `summary` short and human: it is shown in the UI ("Opened Notepad").
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.database.models.tool_permission import PermissionLevel

if TYPE_CHECKING:  # pragma: no cover
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.ai.provider import GeminiProvider
    from app.core.config import Settings


@dataclass
class ToolResult:
    success: bool
    summary: str  # short, user-facing: "Opened Notepad", "Volume set to 40%"
    data: dict[str, Any] = field(default_factory=dict)  # details for the model

    def for_model(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"success": self.success, "summary": self.summary}
        payload.update(self.data)
        return payload


@dataclass
class ToolContext:
    """What a tool may need at runtime. Built per agent run."""

    user_id: int
    settings: "Settings"
    session_factory: "async_sessionmaker[AsyncSession] | None" = None
    gemini: "GeminiProvider | None" = None  # for web search / screen analysis
    channel: str = "web"


class Tool(abc.ABC):
    name: str
    description: str
    permission_level: PermissionLevel = PermissionLevel.confirmation_required
    # True for simple actions whose result summary IS the answer ("Opened
    # Notepad"). The agent then replies directly, saving a model round trip.
    quick_reply: bool = False

    @property
    def input_schema(self) -> dict[str, Any]:
        """JSON schema (OpenAPI subset, as Gemini expects) for the arguments."""
        return {"type": "object", "properties": {}}

    @abc.abstractmethod
    async def execute(self, ctx: ToolContext, **kwargs: Any) -> ToolResult:
        """Run the tool. Must return a ToolResult for expected failures."""

    def confirmation_prompt(self, **kwargs: Any) -> str:
        """Question asked before running a tool that needs confirmation."""
        return f"Do you want me to run {self.name}?"

    def definition(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "permission_level": self.permission_level.value,
        }

    def gemini_declaration(self) -> dict[str, Any]:
        decl: dict[str, Any] = {"name": self.name, "description": self.description}
        schema = self.input_schema
        if schema.get("properties"):
            decl["parameters"] = schema
        return decl
