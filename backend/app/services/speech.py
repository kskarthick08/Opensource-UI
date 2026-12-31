"""Speech-to-text and text-to-speech clients (doc 05, 5.10; doc 01 Flow F).

Both talk to OpenAI-compatible HTTP servers (faster-whisper-server, kokoro-fastapi) on the internal network.
`clean_for_speech` strips what must not be read aloud, and `split_sentences` lets playback start early.
"""
from __future__ import annotations

import re
from typing import Any

import httpx

MAX_TTS_CHARS = 5_000
MAX_SENTENCE_CHARS = 400
FENCE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE = re.compile(r"`([^`]*)`")
CITATION = re.compile(r"\s*\[(?:\d{1,3})(?:\s*,\s*\d{1,3})*\]")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
URL = re.compile(r"https?://\S+")
MD_NOISE = re.compile(r"^[ \t]*(?:#{1,6}|>|[-*+]|\d+\.)[ \t]+", re.MULTILINE)
EMPHASIS = re.compile(r"[*_~]{1,3}")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n{2,}")


def clean_for_speech(text: str) -> str:
    """Plain prose: no code blocks, links, URLs, citation markers or markdown syntax."""
    text = FENCE.sub(" ", text)
    text = INLINE_CODE.sub(r"\1", text)
    text = LINK.sub(r"\1", text)
    text = URL.sub(" ", text)
    text = CITATION.sub("", text)
    text = MD_NOISE.sub("", text)
    text = EMPHASIS.sub("", text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()


def split_sentences(text: str) -> list[str]:
    """Sentence-sized pieces (long ones are cut on whitespace), so each can be synthesized as soon as it is ready."""
    out: list[str] = []
    for part in SENTENCE_END.split(text):
        part = part.strip()
        while len(part) > MAX_SENTENCE_CHARS:
            cut = part.rfind(" ", 0, MAX_SENTENCE_CHARS)
            cut = cut if cut > 0 else MAX_SENTENCE_CHARS
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out


class SpeechUnavailable(RuntimeError):
    """The STT/TTS service did not answer usefully."""


def http_transcriber(base_url: str, model: str, timeout_s: float = 120.0) -> Any:
    async def transcribe(audio: bytes, filename: str, language: str | None) -> dict[str, Any]:
        data = {"model": model, "response_format": "verbose_json", "vad_filter": "true"}
        if language:
            data["language"] = language
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as http:
                r = await http.post(f"{base_url}/v1/audio/transcriptions", data=data,
                                    files={"file": (filename, audio)})
                r.raise_for_status()
                body = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SpeechUnavailable("speech-to-text is unavailable") from exc
        segments = [{"start": s.get("start"), "end": s.get("end"), "text": str(s.get("text", "")).strip()}
                    for s in body.get("segments") or [] if str(s.get("text", "")).strip()]
        return {"text": str(body.get("text", "")).strip(), "language": body.get("language"),
                "duration_s": body.get("duration"), "segments": segments}

    return transcribe


def http_synthesizer(base_url: str, model: str, timeout_s: float = 60.0) -> Any:
    async def synthesize(text: str, voice: str, speed: float) -> bytes:
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as http:
                r = await http.post(f"{base_url}/v1/audio/speech", json={
                    "model": model, "input": text, "voice": voice, "speed": speed, "response_format": "mp3"})
                r.raise_for_status()
                return r.content
        except httpx.HTTPError as exc:
            raise SpeechUnavailable("text-to-speech is unavailable") from exc

    return synthesize


async def list_voices(base_url: str) -> list[dict[str, Any]]:
    """Voices the TTS service offers; an empty list when it does not expose them."""
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.get(f"{base_url}/v1/audio/voices")
            r.raise_for_status()
            raw = r.json().get("voices", [])
    except (httpx.HTTPError, ValueError, AttributeError):
        return []
    return [{"id": v, "name": v, "language": None} if isinstance(v, str)
            else {"id": v.get("id") or v.get("name"), "name": v.get("name") or v.get("id"),
                  "language": v.get("language")} for v in raw]
