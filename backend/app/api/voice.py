"""Voice endpoints (doc 05, 5.10): dictation (STT) and read-aloud (TTS).

TTS cleans the text (no code, links or citation markers), splits it into sentences, synthesizes the first one before
answering (so an outage is a clean 503) and streams the rest as it is produced. The finished audio is cached per user.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.knowledge import get_store
from app.core.config import get_settings
from app.core.deps import Deps, current_user, get_deps, rate_limit
from app.core.errors import ApiError
from app.db.repo import messages as msgs
from app.services.speech import (
    MAX_TTS_CHARS, SpeechUnavailable, clean_for_speech, http_synthesizer, http_transcriber, list_voices,
    split_sentences,
)
from app.services.storage import AUDIO_MIMES, sniff_mime, tts_cache_key

log = logging.getLogger("moa.voice")
router = APIRouter(prefix="/voice")
MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_AUDIO_SECONDS = 600


def get_transcriber(deps: Deps) -> Any:
    if "stt" not in deps.extras:
        s = get_settings()
        deps.extras["stt"] = http_transcriber(s.stt_url, s.stt_model)
    return deps.extras["stt"]


def get_synthesizer(deps: Deps) -> Any:
    if "tts" not in deps.extras:
        s = get_settings()
        deps.extras["tts"] = http_synthesizer(s.tts_url, s.tts_model)
    return deps.extras["tts"]


async def record_usage(deps: Deps, user_id: Any, kind: str, model: str, message_id: Any = None) -> None:
    try:
        async with deps.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO usage_events (user_id, message_id, model_alias, kind) VALUES (%s, %s, %s, %s)",
                (user_id, message_id, model, kind))
    except Exception:  # noqa: BLE001 - metering must never fail the request
        log.warning("could not record %s usage", kind, exc_info=True)


@router.post("/stt", dependencies=[Depends(rate_limit("stt", 30))])
async def speech_to_text(audio: UploadFile = File(...), language: str | None = Form(None),
                         user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise ApiError(413, "payload_too_large", "Audio is limited to 25 MB")
    if not data:
        raise ApiError(422, "validation_error", "The recording is empty")
    mime = sniff_mime(data, audio.filename or "")
    if mime not in AUDIO_MIMES:
        raise ApiError(422, "validation_error", "That is not a supported audio format")
    if language is not None and not (2 <= len(language) <= 8 and language.replace("-", "").isalpha()):
        raise ApiError(422, "validation_error", "Invalid language code")
    try:
        result = await get_transcriber(deps)(data, audio.filename or "audio.webm", language)
    except SpeechUnavailable:
        raise ApiError(503, "speech_unavailable", "Speech recognition is unavailable. Try again shortly.") from None
    if result.get("duration_s") and result["duration_s"] > MAX_AUDIO_SECONDS:
        raise ApiError(413, "payload_too_large", "Recordings are limited to 10 minutes")
    await record_usage(deps, user["id"], "stt", get_settings().stt_model)
    return result


class TtsIn(BaseModel):
    text: str | None = Field(default=None, max_length=50_000)
    message_id: str | None = None
    voice: str | None = Field(default=None, max_length=60, pattern=r"^[A-Za-z0-9_.-]+$")
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


@router.post("/tts", dependencies=[Depends(rate_limit("tts", 30))])
async def text_to_speech(body: TtsIn, user: dict = Depends(current_user),
                         deps: Deps = Depends(get_deps)) -> StreamingResponse:
    if (body.text is None) == (body.message_id is None):
        raise ApiError(422, "validation_error", "Send exactly one of text or message_id")
    message_id = None
    raw = body.text or ""
    if body.message_id is not None:
        async with deps.pool.connection() as conn:
            try:
                row = await msgs.get_owned_message(conn, body.message_id, user["id"])
            except Exception:  # noqa: BLE001 - malformed id
                row = None
        if row is None:
            raise ApiError(404, "not_found", "Message not found")
        message_id, raw = row["id"], row["content"] or ""
    text = clean_for_speech(raw)[:MAX_TTS_CHARS]
    if not text:
        raise ApiError(422, "validation_error", "There is nothing to read aloud")

    settings = get_settings()
    voice = body.voice or settings.tts_default_voice
    key = tts_cache_key(user["id"], text, voice, body.speed)
    store = get_store(deps)
    try:
        cached = await store.get(key)
    except Exception:  # noqa: BLE001 - a miss (or an unreachable cache) just means synthesizing
        cached = None
    headers = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
    if cached:
        return StreamingResponse(iter([cached]), media_type="audio/mpeg", headers=headers)

    synth = get_synthesizer(deps)
    sentences = split_sentences(text)
    try:
        first = await synth(sentences[0], voice, body.speed)  # fail before the response starts
    except SpeechUnavailable:
        raise ApiError(503, "speech_unavailable", "Speech synthesis is unavailable. Try again shortly.") from None
    await record_usage(deps, user["id"], "tts", settings.tts_model, message_id)

    async def chunks() -> AsyncIterator[bytes]:
        parts = [first]
        yield first
        complete = True
        for sentence in sentences[1:]:
            try:
                audio = await synth(sentence, voice, body.speed)
            except SpeechUnavailable:
                complete = False  # the client already has a partial answer; do not cache it
                break
            parts.append(audio)
            yield audio
        if complete:
            try:
                await store.put(key, b"".join(parts), "audio/mpeg")
            except Exception:  # noqa: BLE001
                log.warning("could not cache synthesized speech")

    return StreamingResponse(chunks(), media_type="audio/mpeg", headers=headers)


@router.get("/voices")
async def voices(_: dict = Depends(current_user)) -> dict[str, Any]:
    return {"items": await list_voices(get_settings().tts_url)}
