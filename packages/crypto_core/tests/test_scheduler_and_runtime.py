from __future__ import annotations

import asyncio
import threading
import time

from crypto_core.runtime_config import RuntimeConfig
from crypto_core.scheduler import BackgroundScheduler, TopicEventBus


def test_runtime_config_from_env_defaults_and_overrides(monkeypatch) -> None:
    monkeypatch.delenv("CRYPTOME_PUBLIC_MODE", raising=False)
    monkeypatch.delenv("CRYPTOME_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("CRYPTOME_ENABLE_SCHEDULER", raising=False)
    monkeypatch.delenv("CRYPTOME_CORS_ORIGINS", raising=False)

    cfg = RuntimeConfig.from_env()
    assert cfg.public_mode is False
    # PYTEST_CURRENT_TEST is active during pytest -> scheduler defaults to False
    assert cfg.enable_scheduler is False
    assert cfg.capabilities() == {
        "can_trigger_scan": True,
        "can_sync_funding": True,
        "can_force_refresh": True,
    }

    monkeypatch.setenv("CRYPTOME_PUBLIC_MODE", "true")
    monkeypatch.setenv("CRYPTOME_ADMIN_TOKEN", "my-secret-token")
    monkeypatch.setenv("CRYPTOME_ENABLE_SCHEDULER", "true")
    monkeypatch.setenv("CRYPTOME_INTERVAL_OVERVIEW_SEC", "45")
    monkeypatch.setenv("CRYPTOME_CORS_ORIGINS", "https://cryptome.example.com,https://app.cryptome.example.com")

    pub = RuntimeConfig.from_env()
    assert pub.public_mode is True
    assert pub.admin_token == "my-secret-token"
    assert pub.enable_scheduler is True
    assert pub.overview_interval_sec == 45
    assert pub.cors_origins == ("https://cryptome.example.com", "https://app.cryptome.example.com")
    assert pub.capabilities() == {
        "can_trigger_scan": False,
        "can_sync_funding": False,
        "can_force_refresh": False,
    }


def test_topic_event_bus_async_delivery() -> None:
    bus = TopicEventBus()

    async def run() -> list[dict]:
        loop = asyncio.get_running_loop()
        q = bus.subscribe(loop)
        try:
            st1 = bus.publish("overview", {"regime": "偏多"})
            st2 = bus.publish("overview", {"regime": "震荡"})
            assert st1["version"] == 1
            assert st2["version"] == 2
            # Allow call_soon_threadsafe callbacks to flush
            await asyncio.sleep(0.02)
            ev1 = q.get_nowait()
            ev2 = q.get_nowait()
            return [ev1, ev2]
        finally:
            bus.unsubscribe(q)

    events = asyncio.run(run())
    assert [e["version"] for e in events] == [1, 2]
    assert events[1]["meta"]["regime"] == "震荡"
    assert bus.snapshot()["overview"]["version"] == 2


def test_background_scheduler_runs_handles_errors_and_prevents_overlap() -> None:
    bus = TopicEventBus()
    sched = BackgroundScheduler(bus, max_workers=2)

    ok_calls = 0
    err_calls = 0
    overlap_entered = threading.Event()
    overlap_release = threading.Event()
    slow_runs = 0

    def job_ok():
        nonlocal ok_calls
        ok_calls += 1
        return {"count": ok_calls}

    def job_err():
        nonlocal err_calls
        err_calls += 1
        raise RuntimeError("upstream boom")

    def job_slow():
        nonlocal slow_runs
        slow_runs += 1
        overlap_entered.set()
        overlap_release.wait(timeout=1.5)
        return {"slow": slow_runs}

    sched.register("fast_ok", "overview", 0.08, job_ok, initial_delay_sec=0.0)
    sched.register("failing", "news", 0.10, job_err, initial_delay_sec=0.0)
    sched.register("slow_job", "scanner", 0.05, job_slow, initial_delay_sec=0.0)

    sched.start()
    try:
        assert overlap_entered.wait(timeout=1.0)
        # While slow_job is running, manual trigger must return False (overlap prevented)
        assert sched.trigger("slow_job") is False
        time.sleep(0.25)
        assert slow_runs == 1
        overlap_release.set()
        time.sleep(0.20)
    finally:
        sched.stop(timeout=2.0)

    assert not sched.is_running
    assert ok_calls >= 2
    assert err_calls >= 1

    statuses = {s["name"]: s for s in sched.status()}
    assert statuses["fast_ok"]["last_status"] == "ok"
    assert statuses["failing"]["last_status"] == "error"
    assert "upstream boom" in (statuses["failing"]["last_error"] or "")

    snap = bus.snapshot()
    assert snap["overview"]["version"] >= 2
    assert "news" not in snap
