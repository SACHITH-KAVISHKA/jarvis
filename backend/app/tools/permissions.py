"""Permission model for the (future) tool system.

Phase 1 executes NO tools. This defines the risk taxonomy and the gate logic so
that when real tools arrive, every execution passes through a single, auditable
check. The AI is never given unrestricted shell or system access.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.database.models.tool_permission import PermissionLevel


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    requires_confirmation: bool
    reason: str


class PermissionManager:
    """Decides whether a tool may run given its declared risk level.

    Rules (conservative by default):
      - SAFE                  -> allowed, no confirmation.
      - LOW_RISK              -> allowed only if the user enabled the tool.
      - CONFIRMATION_REQUIRED -> allowed only if enabled AND user confirms.
      - HIGH_RISK             -> always requires explicit confirmation and enablement.
    """

    def evaluate(
        self,
        *,
        level: PermissionLevel,
        enabled: bool,
        user_confirmed: bool,
    ) -> PermissionDecision:
        if level == PermissionLevel.safe:
            return PermissionDecision(True, False, "safe operation")

        if not enabled:
            return PermissionDecision(
                False, False, "tool is not enabled for this user"
            )

        if level == PermissionLevel.low_risk:
            return PermissionDecision(True, False, "low-risk, tool enabled")

        # CONFIRMATION_REQUIRED and HIGH_RISK both need explicit confirmation.
        if user_confirmed:
            return PermissionDecision(True, True, "confirmed by user")
        return PermissionDecision(
            False, True, "explicit user confirmation required"
        )
