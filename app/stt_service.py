"""Optional Turbo STT Service: Groq whisper-large-v3-turbo with Zero-Key Local Fallback."""

from __future__ import annotations

import math
import os
import time
from typing import Any

import httpx

from app.telemetry import emit_log


def is_groq_stt_enabled() -> bool:
    return bool(os.getenv("GROQ_API_KEY", "").strip())


async def transcribe_audio_blob(
    audio_bytes: bytes,
    filename: str = "driver_audio.webm",
    content_type: str = "audio/webm",
    language: str = "hi",
) -> dict[str, Any]:
    """
    Transcribe uploaded audio via Groq whisper-large-v3-turbo when GROQ_API_KEY is configured.
    Falls back gracefully to Browser Web Speech API if no key or if upstream times out.
    """
    t0 = time.perf_counter()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()

    if not groq_key:
        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="STT_ENGINE",
            message="Zero-Key Local Mode active -> using Browser Web Speech API (hi-IN).",
            level="INFO",
            latency_ms=lat,
        )
        return {
            "ok": False,
            "fallback_to_browser": True,
            "engine": "browser-web-speech-hi-IN",
            "transcript": "",
            "confidence": 0.0,
            "latency_ms": lat,
        }

    if not audio_bytes or len(audio_bytes) < 256:
        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        return {
            "ok": False,
            "fallback_to_browser": True,
            "engine": "groq-whisper-large-v3-turbo",
            "transcript": "",
            "confidence": 0.0,
            "latency_ms": lat,
        }

    try:
        files = {"file": (filename, audio_bytes, content_type)}
        data = {
            "model": "whisper-large-v3-turbo",
            "language": language[:2].lower() if language else "hi",
            "response_format": "verbose_json",
            "prompt": (
                "Indian truck driver speaking Hinglish or Hindi: petrol, diesel, saade che hazaar, "
                "Ludhiana, Bhiwandi, Surat, Jaipur, toll, fastag, palledari, puncture, ghante, "
                "maal utar gaya, haan, badlo."
            ),
        }
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {groq_key}"},
                data=data,
                files=files,
            )
            resp.raise_for_status()
            payload = resp.json()

        transcript = (payload.get("text") or "").strip()
        segments = payload.get("segments") or []
        confidence = 0.93
        if segments and isinstance(segments, list):
            avg_lp = segments[0].get("avg_logprob")
            no_speech = segments[0].get("no_speech_prob", 0.0)
            if isinstance(avg_lp, (int, float)):
                prob = math.exp(max(-3.0, min(0.0, float(avg_lp))))
                confidence = round(max(0.1, min(0.99, prob * (1.0 - float(no_speech) * 0.5))), 2)

        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="STT_ENGINE",
            message=(
                f"Groq whisper-large-v3-turbo transcribed ({len(audio_bytes)}B, "
                f"conf={confidence:.2f}): '{transcript}'"
            ),
            level="SUCCESS",
            latency_ms=lat,
            meta={"engine": "whisper-large-v3-turbo", "confidence": confidence},
        )
        return {
            "ok": True,
            "fallback_to_browser": False,
            "engine": "groq-whisper-large-v3-turbo",
            "transcript": transcript,
            "confidence": confidence,
            "latency_ms": lat,
        }
    except Exception as exc:
        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="STT_ENGINE",
            message=f"Groq STT unavailable ({exc}) -> falling back seamlessly to Browser Web Speech.",
            level="WARN",
            latency_ms=lat,
        )
        return {
            "ok": False,
            "fallback_to_browser": True,
            "engine": "browser-web-speech-fallback",
            "transcript": "",
            "confidence": 0.0,
            "latency_ms": lat,
        }
