"""Layer 4 Telemetry: Unified Python stdout + Real-Time SSE Terminal Broadcaster."""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from collections import deque
from datetime import datetime
from typing import Any, AsyncGenerator, Callable

# Ensure Windows consoles / pipes never crash on ₹ or Devanagari UTF-8 characters
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ANSI color codes for authentic live terminal output
_ANSI_RESET = "\033[0m"
_ANSI_DIM = "\033[2m"
_STAGE_COLORS: dict[str, str] = {
    "SYSTEM": "\033[96m",        # Bright Cyan
    "EDGE_GATE": "\033[94m",     # Bright Blue
    "Q1_WORKER": "\033[36m",     # Cyan
    "Q2_WORKER": "\033[95m",     # Magenta / Purple
    "STT_ENGINE": "\033[35m",    # Indigo / Magenta
    "STITCH_AGENT": "\033[92m",  # Bright Green
    "REJECT_FILTER": "\033[91m", # Bright Red
    "LEDGER_DB": "\033[32m",     # Green
    "RETRIEVAL": "\033[93m",     # Bright Yellow / Gold
    "TTS_OUT": "\033[96m",       # Aqua
}
_LEVEL_COLORS: dict[str, str] = {
    "INFO": "\033[37m",
    "WARN": "\033[93m",
    "WARNING": "\033[93m",
    "ERROR": "\033[91m",
    "SUCCESS": "\033[92m",
}

_recent_logs: deque[dict[str, Any]] = deque(maxlen=150)
_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
_state_provider: Callable[[], dict[str, Any]] | None = None


def register_state_provider(provider: Callable[[], dict[str, Any]]) -> None:
    """Register a callback returning live Q1/Q2 queue depths & rolling buffer state."""
    global _state_provider
    _state_provider = provider


def get_system_snapshot() -> dict[str, Any]:
    """Return current live system snapshot if provider is registered."""
    if _state_provider is not None:
        try:
            return _state_provider()
        except Exception:
            return {}
    return {}


def emit_log(
    stage: str,
    message: str,
    level: str = "INFO",
    latency_ms: int | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Simultaneously:
      1. Print a clean timestamped log line directly to Python stdout.
      2. Broadcast the exact JSON log event via SSE to all connected dashboards.
    """
    now = datetime.now()
    ts_display = now.strftime("%H:%M:%S.") + f"{int(now.microsecond / 1000):03d}"
    stage_clean = stage.upper().strip()
    level_clean = level.upper().strip()
    norm_latency = int(round(latency_ms)) if latency_ms is not None else None

    enriched_meta = dict(meta) if meta else {}
    snapshot = get_system_snapshot()
    if snapshot:
        enriched_meta.setdefault("_snapshot", snapshot)

    event: dict[str, Any] = {
        "id": uuid.uuid4().hex[:10],
        "timestamp": ts_display,
        "iso_time": now.isoformat(timespec="milliseconds"),
        "stage": stage_clean,
        "level": level_clean,
        "message": message,
        "latency_ms": norm_latency,
        "meta": enriched_meta,
    }

    _recent_logs.append(event)

    # 1. Print directly to real Python stdout terminal
    stage_color = _STAGE_COLORS.get(stage_clean, "\033[37m")
    lvl_color = _LEVEL_COLORS.get(level_clean, "\033[37m")
    lat_str = f" ({norm_latency}ms)" if norm_latency is not None else ""
    line = (
        f"{_ANSI_DIM}[{ts_display}]{_ANSI_RESET} "
        f"{lvl_color}[{level_clean:<7}]{_ANSI_RESET} "
        f"{stage_color}[{stage_clean:<13}]{_ANSI_RESET}"
        f"{lat_str} {message}"
    )
    try:
        print(line, file=sys.stdout, flush=True)
    except Exception:
        safe_line = line.encode("ascii", errors="replace").decode("ascii")
        print(safe_line, file=sys.stdout, flush=True)

    # 2. Push non-blockingly to all connected SSE browser clients
    stale_queues: list[asyncio.Queue[dict[str, Any]]] = []
    for q in list(_subscribers):
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            try:
                _ = q.get_nowait()
                q.put_nowait(event)
            except Exception:
                stale_queues.append(q)
        except Exception:
            stale_queues.append(q)

    for sq in stale_queues:
        _subscribers.discard(sq)

    return event


def get_recent_logs() -> list[dict[str, Any]]:
    """Return buffered log history for freshly connected dashboards."""
    return list(_recent_logs)


def clear_logs() -> None:
    """Clear buffered log history and notify connected dashboards."""
    _recent_logs.clear()
    emit_log("SYSTEM", "Live terminal log buffer cleared by operator.", level="INFO", latency_ms=0)


async def sse_event_generator() -> AsyncGenerator[str, None]:
    """Async generator yielding Server-Sent Events for GET /api/logs/stream."""
    subscriber_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=250)
    _subscribers.add(subscriber_queue)

    try:
        # Replay recent history + current snapshot immediately upon connection
        init_payload = {
            "type": "history",
            "logs": list(_recent_logs),
            "snapshot": get_system_snapshot(),
        }
        yield f"event: init\ndata: {json.dumps(init_payload, ensure_ascii=False)}\n\n"

        while True:
            try:
                event = await asyncio.wait_for(subscriber_queue.get(), timeout=12.0)
                yield f"event: log\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            except asyncio.TimeoutError:
                # Keep-alive comment + state refresh so SSE never times out
                hb = json.dumps({"snapshot": get_system_snapshot()}, ensure_ascii=False)
                yield f"event: heartbeat\ndata: {hb}\n\n"
    except asyncio.CancelledError:
        raise
    finally:
        _subscribers.discard(subscriber_queue)
