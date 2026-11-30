"""GaadiVaani FastAPI Application — Routes, Lifespan Hooks, SSE Stream & Static Serving."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Load optional .env gracefully; never fail if .env is absent (Zero-Key Mandate)
load_dotenv(override=False)

from app.edge_filter import evaluate_edge_gate
from app.queues import (
    build_full_system_snapshot,
    queue_manager,
    simulate_five_driver_burst,
)
from app.stitch_agent import get_engine_mode, get_session_snapshot, reset_session_draft
from app.storage import (
    clear_or_reset_ledger,
    get_ledger_data,
    init_db,
    retrieve_from_ledger,
)
from app.stt_service import is_groq_stt_enabled, transcribe_audio_blob
from app.telemetry import (
    clear_logs,
    emit_log,
    register_state_provider,
    sse_event_generator,
)

STATIC_DIR = Path("./static")


class VoiceIngestRequest(BaseModel):
    transcript: str = Field(..., description="Recognized Hinglish/Hindi utterance")
    confidence: float | None = Field(default=0.95, ge=0.0, le=1.0)
    rms_db: float | None = Field(default=None)
    garbled: bool = Field(default=False)
    session_id: str = Field(default="default")
    source: str = Field(default="web_speech")


class RetrieveRequest(BaseModel):
    query: str = Field(..., description="Fleet owner Hindi/Hinglish question")


class LedgerResetRequest(BaseModel):
    reseed: bool = Field(default=False)


class ClientTelemetryRequest(BaseModel):
    stage: str = Field(default="EDGE_GATE")
    message: str
    level: str = Field(default="INFO")
    latency_ms: int | None = Field(default=1)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    register_state_provider(build_full_system_snapshot)
    engine = get_engine_mode()
    emit_log(
        stage="SYSTEM",
        message=f"Booting GaadiVaani v1.0.0 [{engine}] on 0.0.0.0:8000",
        level="SUCCESS",
        latency_ms=1,
    )
    init_db()
    await queue_manager.start()
    yield
    await queue_manager.stop()
    emit_log(stage="SYSTEM", message="GaadiVaani workers shut down cleanly.", level="INFO")


app = FastAPI(
    title="GaadiVaani — Voice-First Trip, Expense & Detention Assistant",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/config")
async def api_config() -> dict[str, Any]:
    """Return active zero-key vs cloud turbo capabilities and live snapshot."""
    return {
        "app_name": "GaadiVaani",
        "engine_mode": get_engine_mode(),
        "groq_stt_enabled": is_groq_stt_enabled(),
        "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "supabase_enabled": bool(
            os.getenv("SUPABASE_URL", "").strip() and os.getenv("SUPABASE_KEY", "").strip()
        ),
        "upstash_enabled": bool(
            os.getenv("UPSTASH_REDIS_REST_URL", "").strip()
            and os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
        ),
        "snapshot": build_full_system_snapshot(),
    }


@app.post("/api/voice/ingest")
async def api_voice_ingest(req: VoiceIngestRequest) -> dict[str, Any]:
    """
    Full 4-Layer Voice Pipeline:
      Layer 1: Edge Gate (Noise Guard < 0.75 + < 3 word Junk Filter)
      Layer 2: Non-blocking Q1 / Q2 Dual Async Queue Ingestion
      Layer 3: Stateful 15s Rolling Context-Stitching Agent
      Layer 4: SQLite Ledger Persistence + Live SSE Telemetry
    """
    if req.source == "web_speech":
        emit_log(
            stage="STT_ENGINE",
            message=f"Browser Web Speech ({req.source}, conf={(req.confidence or 0.95):.2f}): '{req.transcript}'",
            level="INFO",
            latency_ms=2,
            meta={"source": req.source, "confidence": req.confidence},
        )

    pre_snap = get_session_snapshot(req.session_id)
    has_incomplete = bool(
        pre_snap.get("active_draft") and pre_snap.get("status") == "INCOMPLETE"
    )

    gate = evaluate_edge_gate(
        transcript=req.transcript,
        confidence=req.confidence,
        rms_db=req.rms_db,
        garbled=req.garbled,
        has_incomplete_draft=has_incomplete,
    )

    if not gate.accepted:
        snap = get_session_snapshot(req.session_id)
        return {
            "accepted": False,
            "status": gate.reason,
            "is_noise_reject": gate.is_noise_reject,
            "tts_hindi": gate.tts_hindi,
            "draft": snap.get("active_draft"),
            "context_snapshot": snap,
            "queue_stats": queue_manager.get_queue_stats(),
            "latency_ms": gate.latency_ms,
        }

    result = await queue_manager.enqueue_and_wait(
        transcript=gate.normalized_text,
        session_id=req.session_id,
        auto_commit=False,
        is_burst=False,
    )

    payload: dict[str, Any] = {
        "accepted": True,
        **result,
        "queue_stats": queue_manager.get_queue_stats(),
    }
    if result.get("status") == "CONFIRMED_SAVED":
        payload["ledger"] = get_ledger_data(limit=50)
    return payload


@app.post("/api/stt")
async def api_stt(
    file: UploadFile = File(...),
    language: str = Form("hi"),
) -> dict[str, Any]:
    """Optional Groq whisper-large-v3-turbo STT endpoint with graceful browser fallback."""
    audio_bytes = await file.read()
    return await transcribe_audio_blob(
        audio_bytes=audio_bytes,
        filename=file.filename or "speech.webm",
        content_type=file.content_type or "audio/webm",
        language=language,
    )


@app.post("/api/retrieve")
async def api_retrieve(req: RetrieveRequest) -> dict[str, Any]:
    """Layer 4 Fleet Owner Voice Q&A Retrieval endpoint."""
    return retrieve_from_ledger(req.query)


@app.get("/api/ledger")
async def api_get_ledger() -> dict[str, Any]:
    """Fetch SQLite trip ledger entries and Owner KPI metrics."""
    return get_ledger_data(limit=100)


@app.post("/api/ledger/reset")
async def api_reset_ledger(req: LedgerResetRequest) -> dict[str, Any]:
    """Clear ledger entries or restore the 2 sample Indian trucking entries."""
    reset_session_draft("default")
    return clear_or_reset_ledger(reseed=req.reseed)


@app.post("/api/burst")
async def api_simulate_burst() -> dict[str, Any]:
    """Trigger concurrent 5-Driver Burst load across Q1 Primary & Q2 Overflow workers."""
    burst_summary = await simulate_five_driver_burst()
    burst_summary["ledger"] = get_ledger_data(limit=100)
    return burst_summary


@app.post("/api/client-log")
async def api_client_log(req: ClientTelemetryRequest) -> dict[str, Any]:
    """Mirror client-side Web Audio RMS Gate / Offline Queue telemetry to stdout + SSE."""
    ev = emit_log(
        stage=req.stage,
        message=req.message,
        level=req.level,
        latency_ms=req.latency_ms,
    )
    return {"ok": True, "event_id": ev["id"]}


@app.post("/api/logs/clear")
async def api_clear_logs() -> dict[str, Any]:
    """Clear terminal log history."""
    clear_logs()
    return {"ok": True}


@app.get("/api/logs/stream")
async def api_logs_stream() -> StreamingResponse:
    """Real-Time Server-Sent Events (SSE) stream mirroring Python stdout terminal logs."""
    headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        sse_event_generator(),
        media_type="text/event-stream",
        headers=headers,
    )


# Mount static frontend directory (./static)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def serve_index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))
