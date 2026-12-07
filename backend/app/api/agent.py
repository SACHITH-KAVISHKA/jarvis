"""Agent endpoints used by the desktop voice app.

POST /api/agent/command  - one spoken/typed command -> reply + actions taken
GET  /api/agent/events   - long-poll for reminders/timers to announce
GET  /api/agent/tools    - what JARVIS can do on this PC (and risk levels)
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.notifications import hub
from app.ai.transcribe import MAX_AUDIO_BYTES, transcribe
from app.core.exceptions import AIProviderError, NotFoundError, ValidationError
from app.ai.service import AIService
from app.api.dependencies import get_ai_service, get_current_user_id, get_db
from app.services.conversation_service import ConversationService
from app.tools.registry import default_registry

router = APIRouter(prefix="/agent", tags=["agent"])


class CommandRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None
    channel: Literal["voice", "web"] = "voice"


class ActionOut(BaseModel):
    tool: str
    status: str
    summary: str


class CommandResponse(BaseModel):
    conversation_id: int
    reply: str
    actions: list[ActionOut]
    error: bool = False


class VoiceCommandResponse(CommandResponse):
    transcript: str


async def run_command(
    *,
    text: str,
    conversation_id: int | None,
    channel: str,
    user_id: int,
    session: AsyncSession,
    ai_service: AIService,
) -> CommandResponse:
    service = ConversationService(session, ai_service)
    try:
        convo, _, is_first = await service.prepare_user_turn(
            user_id=user_id, conversation_id=conversation_id, content=text
        )
    except NotFoundError:  # conversation deleted meanwhile -> start a fresh one
        await session.rollback()
        convo, _, is_first = await service.prepare_user_turn(
            user_id=user_id, conversation_id=None, content=text
        )

    parts: list[str] = []
    actions: list[ActionOut] = []
    error = False
    async for event in service.stream_turn(
        conversation=convo, is_first_turn=is_first, channel=channel
    ):
        if event["type"] == "chunk":
            parts.append(event["text"])
        elif event["type"] == "action":
            actions.append(ActionOut(tool=event["tool"], status=event["status"], summary=event["summary"]))
        elif event["type"] == "error":
            parts = [event["message"]]
            error = True
    return CommandResponse(
        conversation_id=convo.id, reply="".join(parts).strip(), actions=actions, error=error
    )


@router.post("/command", response_model=CommandResponse)
async def command(
    body: CommandRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> CommandResponse:
    return await run_command(
        text=body.text, conversation_id=body.conversation_id, channel=body.channel,
        user_id=user_id, session=session, ai_service=ai_service,
    )


@router.post("/voice", response_model=VoiceCommandResponse)
async def voice_command(
    audio: UploadFile = File(..., description="WAV recording of the spoken command"),
    conversation_id: int | None = Form(None),
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> VoiceCommandResponse:
    """Spoken command: transcribe (Gemini) then run it like /command."""
    if ai_service.gemini is None:
        raise AIProviderError("Voice commands need AI_PROVIDER=gemini")
    raw = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(raw) > MAX_AUDIO_BYTES:
        raise ValidationError("Recording is too long")
    transcript = await transcribe(ai_service.gemini, raw, audio.content_type or "audio/wav")
    if not transcript:
        return VoiceCommandResponse(
            conversation_id=conversation_id or 0, reply="", actions=[], transcript=""
        )
    result = await run_command(
        text=transcript, conversation_id=conversation_id, channel="voice",
        user_id=user_id, session=session, ai_service=ai_service,
    )
    return VoiceCommandResponse(**result.model_dump(), transcript=transcript)


@router.get("/events")
async def events(
    after: int = Query(-1, description="Last event id seen; -1 = only new events"),
    timeout: float = Query(25, ge=0, le=55),
) -> dict:
    """Long-poll. Pass after=-1 first: returns the current cursor without replaying history."""
    if after < 0:
        return {"events": [], "cursor": hub.last_id}
    found = await hub.wait(after, timeout)
    return {"events": found, "cursor": found[-1]["id"] if found else after}


@router.get("/tools")
async def tools(ai_service: AIService = Depends(get_ai_service)) -> dict:
    return {
        "enabled": ai_service.tools_enabled,
        "tools": default_registry().definitions() if ai_service.tools_enabled else [],
    }
