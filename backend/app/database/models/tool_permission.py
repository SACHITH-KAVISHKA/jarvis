"""Tool permission model — foundation for the future tool/permission system.

No tools execute in Phase 1. This table lets a user's granted permission level
per tool be persisted so the permission gate has real state to read later.
"""
from __future__ import annotations

import enum

from sqlalchemy import Boolean, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models.base import Base, TimestampMixin


class PermissionLevel(str, enum.Enum):
    safe = "safe"
    low_risk = "low_risk"
    confirmation_required = "confirmation_required"
    high_risk = "high_risk"


class ToolPermission(Base, TimestampMixin):
    __tablename__ = "tool_permissions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False)
    permission_level: Mapped[PermissionLevel] = mapped_column(
        Enum(PermissionLevel), nullable=False, default=PermissionLevel.confirmation_required
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "tool_name", name="uq_tool_permissions_user_tool"),
    )
