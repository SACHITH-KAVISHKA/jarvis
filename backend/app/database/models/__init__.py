"""ORM models.

Importing every model here ensures they are all registered on `Base.metadata`
so Alembic autogenerate and `create_all` see the full schema.
"""
from app.database.models.audit_log import AuditLog
from app.database.models.base import Base
from app.database.models.conversation import Conversation, Message, MessageRole
from app.database.models.memory import Memory, MemoryType
from app.database.models.preference import UserPreference
from app.database.models.telegram_chat import TelegramChat
from app.database.models.tool_permission import PermissionLevel, ToolPermission
from app.database.models.user import User

__all__ = [
    "Base",
    "User",
    "Conversation",
    "Message",
    "MessageRole",
    "Memory",
    "MemoryType",
    "UserPreference",
    "ToolPermission",
    "PermissionLevel",
    "AuditLog",
    "TelegramChat",
]
