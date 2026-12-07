"""Speech-to-text via Gemini (audio in, exact words out).

Used for the desktop app's spoken commands and Telegram voice notes. Only audio
recorded AFTER the offline wake word is ever sent.
"""
from __future__ import annotations

import base64
import re

from app.ai.provider import GeminiProvider

MAX_AUDIO_BYTES = 10 * 1024 * 1024

_INSTRUCTION = (
    "You are a speech-to-text engine. Write down exactly what the speaker says, "
    "in the language they speak, with normal punctuation. Output ONLY the words. "
    "If there is no intelligible speech (silence, noise, music), output exactly: <none>"
)


async def transcribe(gemini: GeminiProvider, audio: bytes, mime_type: str = "audio/wav") -> str:
    if not audio:
        return ""
    if len(audio) > MAX_AUDIO_BYTES:
        raise ValueError("Audio clip too large")
    data = await gemini.generate_content({
        "systemInstruction": {"parts": [{"text": _INSTRUCTION}]},
        "contents": [{"role": "user", "parts": [
            {"inlineData": {"mimeType": mime_type, "data": base64.b64encode(audio).decode()}},
            {"text": "Transcribe this audio."},
        ]}],
        "generationConfig": {"temperature": 0},
    }, timeout=30, prefer_lite=True)  # lite models: fast and accurate enough for STT
    cand = (data.get("candidates") or [{}])[0]
    text = "".join(
        p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought")
    ).strip().strip('"').strip()
    if not text or re.fullmatch(r"<?\s*none\s*>?\.?", text, re.I):
        return ""
    return text
