"""Market overview & news endpoints for the CryptoMe default homepage."""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import APIRouter, Query, Request

from apps.api.routers.auth import resolve_current_user
from apps.api.security import is_admin_request
from crypto_core.auth_store import AuthStore
from crypto_core.execution import PaperBroker
from crypto_core.market_overview import MarketOverviewService
from crypto_core.oauth_providers import AuthConfig
from crypto_core.runtime_config import RuntimeConfig
from crypto_core.scheduler import TopicEventBus


def build_overview_router(
    broker_factory: Callable[[], PaperBroker],
    service: MarketOverviewService | None = None,
    *,
    config: RuntimeConfig | None = None,
    event_bus: TopicEventBus | None = None,
    broker_for_user: Callable[[str], PaperBroker] | None = None,
    auth_store: AuthStore | None = None,
    auth_config: AuthConfig | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/overview", tags=["overview"])
    svc = service or MarketOverviewService()
    cfg = config or RuntimeConfig(enable_scheduler=False)

    @router.get("")
    def get_overview(
        request: Request,
        refresh: bool = Query(default=False),
        live: bool = Query(default=True),
        news_lang: Literal["all", "zh", "en"] = Query(default="all"),
        important_only: bool = Query(default=False),
    ) -> dict[str, Any]:
        user = (
            resolve_current_user(request, auth_store, auth_config)
            if auth_store is not None and auth_config is not None
            else None
        )
        effective_refresh = refresh
        if cfg.public_mode and refresh and not is_admin_request(request, cfg, user=user):
            effective_refresh = False

        payload = dict(
            svc.get_overview(
                refresh=effective_refresh,
                live=live,
                news_lang=news_lang,
                important_only=important_only,
            )
        )
        if effective_refresh and live and event_bus is not None:
            regime = payload.get("regime") or {}
            event_bus.publish(
                "overview",
                {"regime": regime.get("label"), "stale": bool(payload.get("stale"))},
            )

        workbench = dict(payload.get("workbench") or {})
        paper_summary: dict[str, Any] | None = None
        if user is not None:
            try:
                broker = broker_for_user(user.id) if broker_for_user is not None else broker_factory()
                paper_summary = broker.summary().to_dict()
            except Exception:
                paper_summary = None
        elif not cfg.public_mode:
            try:
                paper_summary = broker_factory().summary().to_dict()
            except Exception:
                paper_summary = None
        workbench["paper"] = paper_summary
        payload["workbench"] = workbench
        return payload

    @router.get("/news")
    def get_overview_news(
        request: Request,
        refresh: bool = Query(default=False),
        live: bool = Query(default=True),
        lang: Literal["all", "zh", "en"] = Query(default="all"),
        important_only: bool = Query(default=False),
        category: str | None = Query(default=None),
        limit: int = Query(default=40, ge=5, le=100),
    ) -> dict[str, Any]:
        user = (
            resolve_current_user(request, auth_store, auth_config)
            if auth_store is not None and auth_config is not None
            else None
        )
        effective_refresh = refresh
        if cfg.public_mode and refresh and not is_admin_request(request, cfg, user=user):
            effective_refresh = False

        res = svc.get_news(
            refresh=effective_refresh,
            live=live,
            lang=lang,
            important_only=important_only,
            category=category,
            limit=limit,
        )
        if effective_refresh and live and event_bus is not None:
            event_bus.publish("news", {"total": res.get("total", 0)})
        return res

    return router
