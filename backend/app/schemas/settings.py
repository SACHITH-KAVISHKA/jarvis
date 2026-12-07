"""Settings schemas.

Settings are stored per-user as key/value preferences. This schema defines the
known Phase-1 settings and their defaults. The `system` block is read-only and
reflects real backend state (never hard-coded on the client).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class AppearanceSettings(BaseModel):
    theme: Literal["dark", "light", "system"] = "dark"


class AISettings(BaseModel):
    provider: str = "mock"
    model: str = "claude-sonnet-4-5"
    response_style: Literal["concise", "balanced", "detailed"] = "balanced"


class ConversationSettings(BaseModel):
    enter_to_send: bool = True
    show_timestamps: bool = True
    # Read assistant replies aloud (browser text-to-speech, web app only).
    speak_replies: bool = False
    # Always listen for the wake word "Jarvis" while the web app is open.
    wake_word: bool = False


class PrivacySettings(BaseModel):
    save_history: bool = True
    memory_enabled: bool = False


class SystemInfo(BaseModel):
    backend: str
    database: str
    ai: str
    app_version: str


class SettingsRead(BaseModel):
    appearance: AppearanceSettings = Field(default_factory=AppearanceSettings)
    ai: AISettings = Field(default_factory=AISettings)
    conversation: ConversationSettings = Field(default_factory=ConversationSettings)
    privacy: PrivacySettings = Field(default_factory=PrivacySettings)
    system: SystemInfo


class SettingsUpdate(BaseModel):
    """All sections optional — only provided sections are updated."""

    appearance: AppearanceSettings | None = None
    ai: AISettings | None = None
    conversation: ConversationSettings | None = None
    privacy: PrivacySettings | None = None
