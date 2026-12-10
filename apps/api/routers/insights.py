"""Public insights (signal track record, portfolio checkup) and user alert subscription endpoints."""

from __future__ import annotations

import os
import threading
import time
import urllib.parse
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from apps.api.routers.auth import resolve_current_user
from crypto_core.alerts import format_daily_brief_text, send_alert_message
from crypto_core.auth_store import AuthStore
from crypto_core.coin_hub import CoinQuantHubService
from crypto_core.market_overview import CORE_SYMBOLS, MarketOverviewService
from crypto_core.oauth_providers import AuthConfig
from crypto_core.public_insights import (
    compute_portfolio_checkup,
    compute_signal_track_record,
)
from crypto_core.runtime_config import RuntimeConfig


class AlertSubscriptionBody(BaseModel):
    enabled: bool = False
    channel: Literal["webhook", "telegram"] = "webhook"
    webhook_url: str = ""
    telegram_chat_id: str = ""
    daily_brief: bool = True
    funding_extreme_alert: bool = True
    scanner_hit_alert: bool = True


def build_insights_router(
    auth_store: AuthStore,
    auth_config: AuthConfig,
    runtime_config: RuntimeConfig,
    hub_service: CoinQuantHubService,
    overview_service: MarketOverviewService,
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["insights", "alerts"])
    cache_lock = threading.Lock()
    track_cache: dict[int, tuple[float, dict[str, Any]]] = {}

    def _resolve_uid(request: Request, *, require_auth_in_public: bool) -> tuple[str | None, bool]:
        user = resolve_current_user(request, auth_store, auth_config)
        if user is not None:
            return (user.id, True)
        if not runtime_config.public_mode:
            return (auth_store.ensure_local_user().id, False)
        if require_auth_in_public:
            raise HTTPException(status_code=401, detail="请先登录后保存并启用个人推送订阅")
        return (None, False)

    def _build_preview(uid: str | None) -> str:
        try:
            ov = overview_service.get_overview(live=False)
        except Exception:
            ov = {}
        try:
            if uid is not None:
                saved = [r["symbol"] for r in auth_store.list_watchlist(uid)]
                syms = saved or list(CORE_SYMBOLS)
            else:
                syms = list(CORE_SYMBOLS)
            quotes = hub_service.get_watchlist_quotes(syms[:6], live=False)
        except Exception:
            quotes = []
        return format_daily_brief_text(ov, quotes)

    @router.get("/insights/track-record")
    def get_track_record(limit: int = Query(default=30, ge=5, le=100)) -> dict[str, Any]:
        now = time.monotonic()
        with cache_lock:
            cached = track_cache.get(limit)
            if cached is not None and (now - cached[0]) < 600.0:
                return cached[1]
        res = compute_signal_track_record(
            scanner_data_dir=hub_service.scanner_data_dir,
            market_data_dir=hub_service.market_data_dir,
            limit=limit,
        )
        with cache_lock:
            track_cache[limit] = (now, res)
        return res

    @router.get("/insights/portfolio-checkup")
    def get_portfolio_checkup(
        symbols: str = Query(default="BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT,XRPUSDT"),
        days: int = Query(default=90, ge=20, le=365),
    ) -> dict[str, Any]:
        sym_list = [s.strip() for s in symbols.split(",") if s.strip()]
        return compute_portfolio_checkup(
            sym_list,
            days=days,
            market_data_dir=hub_service.market_data_dir,
        )

    @router.get("/alerts/subscription")
    def get_alert_subscription(request: Request) -> dict[str, Any]:
        uid, authenticated = _resolve_uid(request, require_auth_in_public=False)
        sub = (
            auth_store.get_alert_subscription(uid)
            if uid is not None
            else auth_store.default_alert_subscription()
        )
        return {
            "authenticated": authenticated,
            "telegram_configured": bool(os.environ.get("CRYPTOME_TELEGRAM_BOT_TOKEN")),
            "subscription": sub,
            "preview_text": _build_preview(uid),
        }

    @router.put("/alerts/subscription")
    def save_alert_subscription(
        body: AlertSubscriptionBody,
        request: Request,
    ) -> dict[str, Any]:
        uid, _ = _resolve_uid(request, require_auth_in_public=True)
        assert uid is not None
        if body.enabled and body.channel == "webhook":
            parsed = urllib.parse.urlparse(body.webhook_url.strip())
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise HTTPException(status_code=400, detail="请填写有效的 http/https Webhook 地址")
        if body.enabled and body.channel == "telegram" and not body.telegram_chat_id.strip():
            raise HTTPException(status_code=400, detail="启用 Telegram 推送时请填写 Chat ID")

        saved = auth_store.upsert_alert_subscription(uid, body.model_dump())
        return {
            "subscription": saved,
            "preview_text": _build_preview(uid),
        }

    @router.post("/alerts/test")
    def test_alert(request: Request) -> dict[str, Any]:
        uid, _ = _resolve_uid(request, require_auth_in_public=True)
        assert uid is not None
        sub = auth_store.get_alert_subscription(uid)
        preview = _build_preview(uid)
        sent, detail = send_alert_message(
            sub["channel"],
            text=preview,
            webhook_url=sub["webhook_url"],
            telegram_chat_id=sub["telegram_chat_id"],
        )
        return {
            "sent": sent,
            "detail": detail,
            "preview_text": preview,
        }

    return router
