"""Thread-safe topic event bus and lightweight background job scheduler."""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TopicEventBus:
    """In-process pub/sub bridging background worker threads to async SSE clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._topics: dict[str, dict[str, Any]] = {}
        self._subscribers: dict[asyncio.Queue[dict[str, Any]], asyncio.AbstractEventLoop] = {}
        self._shutdown = False

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
        with self._lock:
            self._subscribers[queue] = loop
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.pop(queue, None)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {
                topic: {
                    "version": int(state["version"]),
                    "updated_at": state["updated_at"],
                    "meta": dict(state.get("meta") or {}),
                }
                for topic, state in self._topics.items()
            }

    @staticmethod
    def _enqueue_nowait(queue: asyncio.Queue[dict[str, Any]], payload: dict[str, Any]) -> None:
        try:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(payload)
        except Exception:
            pass

    def publish(self, topic: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            prev = self._topics.get(topic)
            version = (int(prev["version"]) + 1) if prev else 1
            state = {
                "topic": topic,
                "version": version,
                "updated_at": _now_iso(),
                "meta": dict(meta or {}),
            }
            self._topics[topic] = state
            subs = list(self._subscribers.items())

        for queue, loop in subs:
            if loop.is_closed():
                self.unsubscribe(queue)
                continue
            try:
                loop.call_soon_threadsafe(self._enqueue_nowait, queue, dict(state))
            except RuntimeError:
                self.unsubscribe(queue)
        return dict(state)

    def close_all(self) -> None:
        with self._lock:
            self._shutdown = True
            subs = list(self._subscribers.items())
            self._subscribers.clear()
        sentinel = {"topic": "__shutdown__", "version": 0, "updated_at": _now_iso(), "meta": {}}
        for queue, loop in subs:
            if not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(self._enqueue_nowait, queue, sentinel)
                except RuntimeError:
                    pass


@dataclass
class _ScheduledJob:
    name: str
    topic: str
    interval_sec: float
    fn: Callable[[], dict[str, Any] | None]
    next_run_mono: float
    running: bool = False
    run_count: int = 0
    last_status: str = "idle"
    last_finished_at: str | None = None
    last_duration_ms: int | None = None
    last_error: str | None = None
    last_meta: dict[str, Any] = field(default_factory=dict)


class BackgroundScheduler:
    """Periodic non-overlapping job runner publishing completions to TopicEventBus."""

    def __init__(self, event_bus: TopicEventBus, *, max_workers: int = 3) -> None:
        self.event_bus = event_bus
        self._max_workers = max(1, max_workers)
        self._lock = threading.Lock()
        self._jobs: dict[str, _ScheduledJob] = {}
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._pool: ThreadPoolExecutor | None = None
        self._running = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def register(
        self,
        name: str,
        topic: str,
        interval_sec: float,
        fn: Callable[[], dict[str, Any] | None],
        *,
        initial_delay_sec: float = 0.0,
    ) -> None:
        now = time.monotonic()
        with self._lock:
            self._jobs[name] = _ScheduledJob(
                name=name,
                topic=topic,
                interval_sec=max(0.05, float(interval_sec)),
                fn=fn,
                next_run_mono=now + max(0.0, float(initial_delay_sec)),
            )

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._stop_event.clear()
            self._pool = ThreadPoolExecutor(
                max_workers=self._max_workers, thread_name_prefix="cryptome-sched"
            )
            self._running = True
            self._thread = threading.Thread(
                target=self._loop, name="cryptome-scheduler", daemon=True
            )
            self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._stop_event.set()
            thread = self._thread
            pool = self._pool
            self._thread = None
            self._pool = None

        self.event_bus.close_all()
        if thread is not None:
            thread.join(timeout=timeout)
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)

    def trigger(self, name: str) -> bool:
        with self._lock:
            job = self._jobs.get(name)
            if job is None or job.running:
                return False
            job.running = True
            pool = self._pool
        if pool is not None:
            pool.submit(self._execute_job, job)
        else:
            threading.Thread(
                target=self._execute_job,
                args=(job,),
                name=f"cryptome-job-{name}",
                daemon=True,
            ).start()
        return True

    def status(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            items: list[dict[str, Any]] = []
            for job in self._jobs.values():
                items.append(
                    {
                        "name": job.name,
                        "topic": job.topic,
                        "interval_sec": job.interval_sec,
                        "running": job.running,
                        "run_count": job.run_count,
                        "last_status": job.last_status,
                        "last_finished_at": job.last_finished_at,
                        "last_duration_ms": job.last_duration_ms,
                        "last_error": job.last_error,
                        "next_run_in_sec": round(max(0.0, job.next_run_mono - now), 1),
                    }
                )
            return items

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.monotonic()
            due: list[_ScheduledJob] = []
            with self._lock:
                pool = self._pool
                for job in self._jobs.values():
                    if not job.running and now >= job.next_run_mono:
                        job.running = True
                        job.next_run_mono = now + job.interval_sec
                        due.append(job)

            if pool is not None:
                for job in due:
                    if self._stop_event.is_set():
                        with self._lock:
                            job.running = False
                        break
                    try:
                        pool.submit(self._execute_job, job)
                    except RuntimeError:
                        with self._lock:
                            job.running = False

            self._stop_event.wait(0.25)

    def _execute_job(self, job: _ScheduledJob) -> None:
        t0 = time.monotonic()
        try:
            meta = job.fn()
            duration_ms = int((time.monotonic() - t0) * 1000)
            with self._lock:
                job.run_count += 1
                job.last_status = "ok"
                job.last_finished_at = _now_iso()
                job.last_duration_ms = duration_ms
                job.last_error = None
                job.last_meta = dict(meta or {})
                job.next_run_mono = time.monotonic() + job.interval_sec
                job.running = False
            self.event_bus.publish(job.topic, meta)
        except Exception as exc:  # noqa: BLE001
            duration_ms = int((time.monotonic() - t0) * 1000)
            with self._lock:
                job.run_count += 1
                job.last_status = "error"
                job.last_finished_at = _now_iso()
                job.last_duration_ms = duration_ms
                job.last_error = str(exc)[:300]
                job.next_run_mono = time.monotonic() + job.interval_sec
                job.running = False
