"""Layer 2: Concurrent Dual Ingestion Queues (Q1 Primary + Q2 Overflow/Burst Worker)."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from app.edge_filter import evaluate_edge_gate
from app.stitch_agent import get_session_snapshot, process_utterance
from app.telemetry import emit_log


@dataclass
class IngestionJob:
    job_id: str
    transcript: str
    session_id: str
    enqueued_at: float
    target_queue: str
    auto_commit: bool
    is_burst: bool
    future: asyncio.Future[dict[str, Any]]


class DualIngestionQueueManager:
    """Manages Q1 (Primary Live Stream) and Q2 (Overflow / Burst) concurrent async workers."""

    def __init__(self) -> None:
        self.q1: asyncio.Queue[IngestionJob] | None = None
        self.q2: asyncio.Queue[IngestionJob] | None = None
        self._q1_busy: bool = False
        self._q2_busy: bool = False
        self.q1_processed: int = 0
        self.q2_processed: int = 0
        self._tasks: list[asyncio.Task[None]] = []
        self._running: bool = False

    async def start(self) -> None:
        if self._running:
            return
        self.q1 = asyncio.Queue()
        self.q2 = asyncio.Queue()
        self._running = True
        self._tasks = [
            asyncio.create_task(self._worker_loop("Q1_WORKER", self.q1, is_q1=True)),
            asyncio.create_task(self._worker_loop("Q2_WORKER", self.q2, is_q1=False)),
        ]
        upstash_active = bool(
            os.getenv("UPSTASH_REDIS_REST_URL", "").strip()
            and os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
        )
        mode_note = " + Upstash Redis REST Mirror" if upstash_active else " (Local In-Memory Async)"
        emit_log(
            stage="SYSTEM",
            message=f"Dual Ingestion Workers online: Q1_WORKER (Primary) & Q2_WORKER (Overflow){mode_note}.",
            level="SUCCESS",
            latency_ms=1,
        )

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    def get_queue_stats(self) -> dict[str, Any]:
        q1_waiting = self.q1.qsize() if self.q1 else 0
        q2_waiting = self.q2.qsize() if self.q2 else 0
        return {
            "q1_depth": q1_waiting + (1 if self._q1_busy else 0),
            "q2_depth": q2_waiting + (1 if self._q2_busy else 0),
            "q1_waiting": q1_waiting,
            "q2_waiting": q2_waiting,
            "q1_busy": self._q1_busy,
            "q2_busy": self._q2_busy,
            "q1_processed": self.q1_processed,
            "q2_processed": self.q2_processed,
        }

    async def _mirror_to_upstash(self, queue_name: str, job: IngestionJob) -> None:
        """Optional non-blocking Upstash Redis REST mirror when env keys exist."""
        redis_url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
        redis_token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
        if not redis_url or not redis_token:
            return
        try:
            payload = [
                "LPUSH",
                f"gaadivaani:{queue_name.lower()}",
                json.dumps(
                    {
                        "job_id": job.job_id,
                        "session_id": job.session_id,
                        "transcript": job.transcript,
                        "ts": job.enqueued_at,
                    }
                ),
            ]
            async with httpx.AsyncClient(timeout=2.0) as client:
                await client.post(
                    redis_url,
                    headers={"Authorization": f"Bearer {redis_token}"},
                    json=payload,
                )
        except Exception:
            pass

    async def enqueue_and_wait(
        self,
        transcript: str,
        session_id: str = "default",
        auto_commit: bool = False,
        is_burst: bool = False,
    ) -> dict[str, Any]:
        """Route speech chunk non-blockingly to Q1 (or Q2 when Q1 is busy/under burst)."""
        if not self._running or self.q1 is None or self.q2 is None:
            await self.start()
        assert self.q1 is not None and self.q2 is not None

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()

        q1_load = self.q1.qsize() + (1 if self._q1_busy else 0)
        q2_load = self.q2.qsize() + (1 if self._q2_busy else 0)

        # Route to Q1 if free; overflow to Q2 when Q1 is busy or has higher/equal burst pressure
        if q1_load == 0:
            chosen_queue = self.q1
            chosen_name = "Q1_WORKER"
        elif q2_load < q1_load:
            chosen_queue = self.q2
            chosen_name = "Q2_WORKER"
        else:
            chosen_queue = self.q1
            chosen_name = "Q1_WORKER"

        job = IngestionJob(
            job_id=uuid.uuid4().hex[:8],
            transcript=transcript,
            session_id=session_id,
            enqueued_at=time.perf_counter(),
            target_queue=chosen_name,
            auto_commit=auto_commit,
            is_burst=is_burst,
            future=fut,
        )

        chosen_queue.put_nowait(job)
        asyncio.create_task(self._mirror_to_upstash(chosen_name, job))

        route_note = (
            "Primary stream clear -> routed to Q1"
            if chosen_name == "Q1_WORKER" and q1_load == 0
            else f"Burst/Overflow active (Q1 load={q1_load}, Q2 load={q2_load}) -> routed to {chosen_name}"
        )
        emit_log(
            stage=chosen_name,
            message=f"ENQUEUED job #{job.job_id} ({route_note}): '{transcript}'",
            level="INFO",
            latency_ms=1,
            meta={"job_id": job.job_id, "queue": chosen_name, "stats": self.get_queue_stats()},
        )

        return await fut

    async def _worker_loop(
        self,
        worker_name: str,
        queue: asyncio.Queue[IngestionJob],
        is_q1: bool,
    ) -> None:
        while self._running:
            job = await queue.get()
            t_start = time.perf_counter()
            if is_q1:
                self._q1_busy = True
            else:
                self._q2_busy = True

            try:
                wait_ms = max(1, int(round((t_start - job.enqueued_at) * 1000)))
                emit_log(
                    stage=worker_name,
                    message=f"DEQUEUED job #{job.job_id} (queue wait {wait_ms}ms) -> dispatching to Stitch Agent",
                    level="INFO",
                    latency_ms=wait_ms,
                    meta={"job_id": job.job_id, "stats": self.get_queue_stats()},
                )

                # Realistic async yield during multi-driver burst so concurrent Q1 & Q2 execution is visibly observable
                if job.is_burst:
                    await asyncio.sleep(0.09)

                result = await process_utterance(
                    transcript=job.transcript,
                    session_id=job.session_id,
                    worker_name=worker_name,
                    auto_commit=job.auto_commit,
                )

                if is_q1:
                    self.q1_processed += 1
                else:
                    self.q2_processed += 1

                exec_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
                emit_log(
                    stage=worker_name,
                    message=f"COMPLETED job #{job.job_id} -> status={result.get('status')}",
                    level="SUCCESS" if result.get("status") != "REJECTED_CHATTER" else "WARN",
                    latency_ms=exec_ms,
                    meta={"job_id": job.job_id, "stats": self.get_queue_stats()},
                )

                if not job.future.done():
                    job.future.set_result(result)
            except Exception as exc:
                emit_log(
                    stage=worker_name,
                    message=f"Worker error on job #{job.job_id}: {exc}",
                    level="ERROR",
                    latency_ms=1,
                )
                if not job.future.done():
                    job.future.set_exception(exc)
            finally:
                if is_q1:
                    self._q1_busy = False
                else:
                    self._q2_busy = False
                queue.task_done()


queue_manager = DualIngestionQueueManager()


def build_full_system_snapshot() -> dict[str, Any]:
    """Unified snapshot of Q1/Q2 depths + Rolling Context Buffer for SSE live dashboard."""
    return {
        "queues": queue_manager.get_queue_stats(),
        "context": get_session_snapshot("default"),
    }


async def simulate_five_driver_burst() -> dict[str, Any]:
    """
    Simulate 5 Indian truck drivers transmitting voice chunks simultaneously
    to demonstrate non-blocking Q1 Primary + Q2 Overflow concurrency in real time.
    """
    t0 = time.perf_counter()
    burst_drivers = [
        (
            "burst-pb10",
            "Ludhiana factory gate par 3 ghante se khada hoon aur saade chaar hazaar ka diesel bharwaya",
        ),
        (
            "burst-mh04",
            "Bhiwandi naka par paanch sau rupaye fastag toll kata",
        ),
        (
            "burst-gj05",
            "Surat warehouse par maal utar gaya aur dedh hazaar palledari lagi",
        ),
        (
            "burst-hr55",
            "Aaj mausam bahut garmi wala hai yaar",
        ),
        (
            "burst-rj14",
            "Jaipur highway par tyre puncture banwaya 800 rupaye lage",
        ),
    ]

    emit_log(
        stage="SYSTEM",
        message="⚡ TRIGGERED 5-DRIVER CONCURRENT BURST TEST -> Routing simultaneously across Q1 & Q2!",
        level="WARN",
        latency_ms=1,
        meta={"burst_size": len(burst_drivers)},
    )

    async def _run_single_driver(driver_id: str, text: str) -> dict[str, Any]:
        gate = evaluate_edge_gate(transcript=text, confidence=0.94)
        if not gate.accepted:
            return {"driver": driver_id, "status": "EDGE_DROPPED", "reason": gate.reason}
        res = await queue_manager.enqueue_and_wait(
            transcript=gate.normalized_text,
            session_id=driver_id,
            auto_commit=True,
            is_burst=True,
        )
        return {
            "driver": driver_id,
            "worker": res.get("worker"),
            "status": res.get("status"),
            "saved_entry": res.get("saved_entry"),
        }

    results = await asyncio.gather(
        *(_run_single_driver(d_id, utter) for d_id, utter in burst_drivers)
    )
    total_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))

    q1_cnt = sum(1 for r in results if r.get("worker") == "Q1_WORKER")
    q2_cnt = sum(1 for r in results if r.get("worker") == "Q2_WORKER")

    emit_log(
        stage="SYSTEM",
        message=(
            f"5-Driver Burst Completed in {total_ms}ms — "
            f"Q1 handled {q1_cnt} streams, Q2 overflow handled {q2_cnt} streams."
        ),
        level="SUCCESS",
        latency_ms=total_ms,
        meta={"q1_burst_handled": q1_cnt, "q2_burst_handled": q2_cnt},
    )

    return {
        "burst_count": len(results),
        "total_latency_ms": total_ms,
        "q1_handled": q1_cnt,
        "q2_handled": q2_cnt,
        "results": results,
        "queue_stats": queue_manager.get_queue_stats(),
    }
