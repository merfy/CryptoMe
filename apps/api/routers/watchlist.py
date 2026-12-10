"""Watchlist CRUD, Binance symbol search, and unified /api/coins/:symbol/hub endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from apps.api.routers.auth import resolve_current_user
from crypto_core.auth_store import AuthStore
from crypto_core.coin_hub import CoinQuantHubService
from crypto_core.market_overview import CORE_SYMBOLS, MarketOverviewService
from crypto_core.oauth_providers import AuthConfig
from crypto_core.runtime_config import RuntimeConfig
from crypto_core.scheduler import BackgroundScheduler


class AddWatchlistRequest(BaseModel):
    symbol: str
    note: str = ""


def build_watchlist_router(
    auth_store: AuthStore,
    auth_config: AuthConfig,
    runtime_config: RuntimeConfig,
    hub_service: CoinQuantHubService,
    overview_service: MarketOverviewService,
    scheduler: BackgroundScheduler | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["watchlist", "coins"])

    def _resolve_watchlist_user_id(request: Request, *, require_auth_in_public: bool) -> tuple[str | None, bool]:
        user = resolve_current_user(request, auth_store, auth_config)
        if user is not None:
            return (user.id, True)
        if not runtime_config.public_mode:
            return (auth_store.ensure_local_user().id, False)
        if require_auth_in_public:
            raise HTTPException(status_code=401, detail="请先登录后管理个人自选币种")
        return (None, False)

    @router.get("/symbols/search")
    def search_symbols(
        q: str = Query(default=""),
        limit: int = Query(default=15, ge=1, le=50),
    ) -> dict[str, Any]:
        items = hub_service.catalog.search(q, limit=limit)
        return {"query": q, "items": items, "total": len(items)}

    @router.get("/watchlist")
    def get_watchlist(
        request: Request,
        live: bool = Query(default=True),
        symbols: str | None = Query(default=None),
    ) -> dict[str, Any]:
        uid, authenticated = _resolve_watchlist_user_id(request, require_auth_in_public=False)
        if uid is None:
            if symbols is not None:
                guest_syms: list[str] = []
                for raw in symbols.split(","):
                    norm = auth_store.normalize_symbol(raw)
                    if norm and hub_service.catalog.is_valid_symbol(norm) and norm not in guest_syms:
                        guest_syms.append(norm)
                    if len(guest_syms) >= 20:
                        break
                quotes = hub_service.get_watchlist_quotes(guest_syms, live=live)
                return {
                    "authenticated": False,
                    "local_mode": False,
                    "is_default_preview": False,
                    "is_guest_local": True,
                    "max_items": 20,
                    "items": quotes,
                }
            quotes = hub_service.get_watchlist_quotes(CORE_SYMBOLS, live=live)
            return {
                "authenticated": False,
                "local_mode": False,
                "is_default_preview": True,
                "is_guest_local": False,
                "max_items": 20,
                "items": quotes,
            }

        saved = auth_store.list_watchlist(uid)
        note_map = {r["symbol"]: r["note"] for r in saved}
        quotes = hub_service.get_watchlist_quotes([r["symbol"] for r in saved], live=live)
        for q in quotes:
            q["note"] = note_map.get(q["symbol"], "")
        return {
            "authenticated": authenticated,
            "local_mode": not runtime_config.public_mode,
            "is_default_preview": False,
            "is_guest_local": False,
            "max_items": 50 if not runtime_config.public_mode else 20,
            "items": quotes,
        }

    @router.post("/watchlist")
    def add_watchlist(body: AddWatchlistRequest, request: Request) -> dict[str, Any]:
        uid, _ = _resolve_watchlist_user_id(request, require_auth_in_public=True)
        assert uid is not None
        sym = auth_store.normalize_symbol(body.symbol)
        if not sym or not hub_service.catalog.is_valid_symbol(sym):
            raise HTTPException(status_code=400, detail=f"无效或未收录的 USDT 交易对：{body.symbol}")

        max_items = 50 if not runtime_config.public_mode else 20
        try:
            item = auth_store.add_watchlist_symbol(uid, sym, note=body.note, max_items=max_items)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        queued = hub_service.ingestion.enqueue(sym)
        if queued and scheduler is not None and scheduler.is_running:
            scheduler.trigger("watchlist_ingest")

        items_count = len(auth_store.list_watchlist(uid))
        return {
            "item": item,
            "queued_for_sync": queued,
            "items_count": items_count,
        }

    @router.delete("/watchlist/{symbol}")
    def remove_watchlist(symbol: str, request: Request) -> dict[str, Any]:
        uid, _ = _resolve_watchlist_user_id(request, require_auth_in_public=True)
        assert uid is not None
        sym = auth_store.normalize_symbol(symbol)
        removed = auth_store.remove_watchlist_symbol(uid, sym)
        return {"removed": removed, "symbol": sym}

    @router.get("/coins/{symbol}/hub")
    def get_coin_hub(
        symbol: str,
        request: Request,
        live: bool = Query(default=True),
        include_derivatives: bool = Query(default=False),
    ) -> dict[str, Any]:
        sym = auth_store.normalize_symbol(symbol)
        if not sym or not hub_service.catalog.is_valid_symbol(sym):
            raise HTTPException(status_code=400, detail=f"无效的交易对符号：{symbol}")

        payload = hub_service.get_coin_hub(
            sym,
            live=live,
            overview_service=overview_service,
            allow_immediate_kline_sync=not runtime_config.public_mode,
            include_live_derivatives=include_derivatives,
        )
        if payload["meta"].get("queued_for_sync") and scheduler is not None and scheduler.is_running:
            scheduler.trigger("watchlist_ingest")

        uid, _ = _resolve_watchlist_user_id(request, require_auth_in_public=False)
        watched = False
        if uid is not None:
            watched = any(item["symbol"] == sym for item in auth_store.list_watchlist(uid))
        payload["meta"]["watched"] = watched
        return payload

    @router.get("/coins/{symbol}/derivatives")
    def get_coin_derivatives(
        symbol: str,
        live: bool = Query(default=True),
    ) -> dict[str, Any]:
        sym = auth_store.normalize_symbol(symbol)
        if not sym or not hub_service.catalog.is_valid_symbol(sym):
            raise HTTPException(status_code=400, detail=f"无效的交易对符号：{symbol}")
        return hub_service.get_coin_live_derivatives(sym, live=live)

    return router
