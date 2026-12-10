"""System, project registry, live SSE stream, and shared market klines endpoints."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from apps.api.routers.auth import resolve_current_user
from apps.api.security import is_admin_request
from crypto_core.auth_store import AuthStore
from crypto_core.market_data import load_symbol_candles
from crypto_core.oauth_providers import AuthConfig
from crypto_core.paths import MARKET_DATA_DIR
from crypto_core.registry import ProjectRegistry
from crypto_core.runtime_config import RuntimeConfig
from crypto_core.scheduler import BackgroundScheduler, TopicEventBus


def _sse_frame(event: str, payload: Any) -> str:
    data = json.dumps(payload, ensure_ascii=False)
    return f"event: {event}\ndata: {data}\n\n"


def build_system_router(
    registry: ProjectRegistry,
    *,
    config: RuntimeConfig | None = None,
    event_bus: TopicEventBus | None = None,
    scheduler: BackgroundScheduler | None = None,
    auth_store: AuthStore | None = None,
    auth_config: AuthConfig | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["system"])
    cfg = config or RuntimeConfig(enable_scheduler=False)
    bus = event_bus or TopicEventBus()

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "projects_count": len(registry.list_projects()),
            "public_mode": cfg.public_mode,
            "scheduler_running": bool(scheduler and scheduler.is_running),
        }

    @router.get("/system/config")
    def system_config(request: Request) -> dict[str, Any]:
        user = (
            resolve_current_user(request, auth_store, auth_config)
            if auth_store is not None and auth_config is not None
            else None
        )
        admin = is_admin_request(request, cfg, user=user)
        caps = (
            {"can_trigger_scan": True, "can_sync_funding": True, "can_force_refresh": True}
            if admin
            else cfg.capabilities()
        )
        return {
            "public_mode": cfg.public_mode,
            "scheduler_enabled": cfg.enable_scheduler,
            "scheduler_running": bool(scheduler and scheduler.is_running),
            "capabilities": caps,
            "topics": bus.snapshot(),
            "jobs": scheduler.status() if scheduler else [],
        }

    @router.get("/stream/events")
    async def stream_events(
        request: Request,
        once: bool = Query(default=False),
    ) -> StreamingResponse:
        async def event_generator() -> AsyncIterator[str]:
            init_payload = {
                "public_mode": cfg.public_mode,
                "topics": bus.snapshot(),
            }
            yield _sse_frame("init", init_payload)
            if once:
                return

            loop = asyncio.get_running_loop()
            queue = bus.subscribe(loop)
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=20.0)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    if item.get("topic") == "__shutdown__":
                        break
                    yield _sse_frame("update", item)
            finally:
                bus.unsubscribe(queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.get("/projects")
    def list_projects() -> dict[str, Any]:
        return {
            "projects": [project.to_dict() for project in registry.list_projects()],
        }

    @router.get("/market/klines/{symbol}")
    def get_klines(
        symbol: str,
        request: Request,
        interval: str = Query(default="1d"),
        limit: int = Query(default=240, ge=10, le=1500),
        live: bool = Query(default=False),
    ) -> dict[str, Any]:
        effective_live = live
        if cfg.public_mode and live and not is_admin_request(request, cfg):
            effective_live = False

        sym = symbol.strip().upper()
        candles, source = load_symbol_candles(
            sym,
            interval=interval,
            limit=limit,
            allow_network=effective_live,
            market_data_dir=MARKET_DATA_DIR,
        )
        if not candles:
            raise HTTPException(
                status_code=404,
                detail=f"No {interval} candles available for {sym} (live={effective_live})",
            )
        return {
            "symbol": sym,
            "interval": interval,
            "source": source,
            "count": len(candles),
            "candles": [
                {
                    "time": c.open_time_ms // 1000,
                    "open_time_ms": c.open_time_ms,
                    "open": c.open,
                    "high": c.high,
                    "low": c.low,
                    "close": c.close,
                    "volume": c.volume,
                    "quote_volume": c.quote_volume,
                }
                for c in candles
            ],
        }

    return router
