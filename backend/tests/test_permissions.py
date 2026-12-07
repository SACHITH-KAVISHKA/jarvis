from app.database.models.tool_permission import PermissionLevel
from app.tools.permissions import PermissionManager
from app.tools.registry import ToolRegistry


def test_safe_tool_allowed_without_confirmation():
    d = PermissionManager().evaluate(
        level=PermissionLevel.safe, enabled=False, user_confirmed=False
    )
    assert d.allowed and not d.requires_confirmation


def test_disabled_tool_denied():
    d = PermissionManager().evaluate(
        level=PermissionLevel.low_risk, enabled=False, user_confirmed=False
    )
    assert not d.allowed


def test_low_risk_enabled_allowed():
    d = PermissionManager().evaluate(
        level=PermissionLevel.low_risk, enabled=True, user_confirmed=False
    )
    assert d.allowed and not d.requires_confirmation


def test_confirmation_required_needs_confirmation():
    mgr = PermissionManager()
    denied = mgr.evaluate(
        level=PermissionLevel.confirmation_required, enabled=True, user_confirmed=False
    )
    assert not denied.allowed and denied.requires_confirmation

    allowed = mgr.evaluate(
        level=PermissionLevel.confirmation_required, enabled=True, user_confirmed=True
    )
    assert allowed.allowed and allowed.requires_confirmation


def test_high_risk_requires_confirmation_and_enable():
    mgr = PermissionManager()
    assert not mgr.evaluate(
        level=PermissionLevel.high_risk, enabled=False, user_confirmed=True
    ).allowed
    assert mgr.evaluate(
        level=PermissionLevel.high_risk, enabled=True, user_confirmed=True
    ).allowed


def test_registry_empty_in_phase_1():
    # Phase 1 ships no executable tools by design.
    assert ToolRegistry().is_empty()
