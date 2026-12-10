"""Paper trading & risk guardrails API endpoints (multi-user isolated)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from apps.api.routers.auth import resolve_current_user
from apps.api.security import is_admin_request
from crypto_core.auth_store import AuthStore
from crypto_core.execution import OrderIntent, PaperBroker
from crypto_core.market_data import BinanceSpotClient, load_symbol_candles
from crypto_core.oauth_providers import AuthConfig
from crypto_core.paths import MARKET_DATA_DIR
from crypto_core.runtime_config import RuntimeConfig


class PaperOrderRequest(BaseModel):
    symbol: str
    side: str = "buy"
    notional_usd: float = Field(gt=0)
    price: float | None = Field(default=None, gt=0)
    stop_price: float | None = Field(default=None, gt=0)
    source_project: str = "manual"
    strategy_id: str = "manual"
    notes: str = ""


class ClosePositionRequest(BaseModel):
    exit_price: float | None = Field(default=None, gt=0)
    reason: str = "manual"


class MarkToMarketRequest(BaseModel):
    prices: dict[str, float] | None = None
    trigger_stops: bool = True
    allow_network: bool = True


class StopToggleRequest(BaseModel):
    stopped: bool


class ResetAccountRequest(BaseModel):
    confirm: bool = False
    initial_equity_usd: float | None = Field(default=None, gt=0)


def _resolve_latest_price(symbol: str, *, allow_network: bool = True) -> float | None:
    sym = symbol.strip().upper()
    if allow_network:
        try:
            tickers = BinanceSpotClient().tickers()
            if sym in tickers and tickers[sym].last_price > 0:
                return tickers[sym].last_price
        except Exception:
            pass
    candles, _ = load_symbol_candles(
        sym,
        interval="1d",
        limit=5,
        allow_network=False,
        market_data_dir=MARKET_DATA_DIR,
    )
    return candles[-1].close if candles else None


def build_trading_router(
    broker_factory: Callable[[], PaperBroker],
    *,
    broker_for_user: Callable[[str], PaperBroker] | None = None,
    auth_store: AuthStore | None = None,
    auth_config: AuthConfig | None = None,
    runtime_config: RuntimeConfig | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/trading/paper", tags=["paper-trading"])
    cfg = runtime_config or RuntimeConfig(enable_scheduler=False)

    def _resolve_broker(request: Request) -> tuple[PaperBroker, bool]:
        user = (
            resolve_current_user(request, auth_store, auth_config)
            if auth_store is not None and auth_config is not None
            else None
        )
        if user is not None:
            if broker_for_user is not None:
                return broker_for_user(user.id), is_admin_request(request, cfg, user=user)
            return broker_factory(), is_admin_request(request, cfg, user=user)
        if cfg.public_mode:
            raise HTTPException(
                status_code=401,
                detail="请先登录后使用个人模拟盘",
            )
        return broker_factory(), is_admin_request(request, cfg)

    @router.get("/summary")
    def get_summary(request: Request) -> dict[str, Any]:
        broker, _ = _resolve_broker(request)
        return broker.summary().to_dict()

    @router.get("/trades")
    def get_trades(request: Request, limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
        broker, _ = _resolve_broker(request)
        items = [t.to_dict() for t in broker.list_trades(limit=limit)]
        return {"items": items, "total": len(items)}

    @router.get("/equity")
    def get_equity(request: Request, limit: int = Query(default=200, ge=1, le=1000)) -> dict[str, Any]:
        broker, _ = _resolve_broker(request)
        items = [pt.to_dict() for pt in broker.equity_curve(limit=limit)]
        return {"items": items, "total": len(items)}

    @router.post("/orders")
    def submit_order(req: PaperOrderRequest, request: Request) -> dict[str, Any]:
        broker, is_admin = _resolve_broker(request)
        allow_net = (not cfg.public_mode) or is_admin
        price = req.price or _resolve_latest_price(req.symbol, allow_network=allow_net)
        if price is None or price <= 0:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot resolve price for {req.symbol}; pass price explicitly",
            )
        result = broker.submit_order(
            OrderIntent(
                symbol=req.symbol.strip().upper(),
                side=req.side,
                notional_usd=req.notional_usd,
                price=price,
                stop_price=req.stop_price,
                source_project=req.source_project,
                strategy_id=req.strategy_id,
                notes=req.notes,
            )
        )
        return result.to_dict()

    @router.post("/positions/{position_id}/close")
    def close_position(
        position_id: int,
        request: Request,
        req: ClosePositionRequest | None = None,
    ) -> dict[str, Any]:
        broker, is_admin = _resolve_broker(request)
        payload = req or ClosePositionRequest()
        summary = broker.summary()
        pos = next((p for p in summary.positions if p.id == position_id), None)
        if pos is None:
            raise HTTPException(status_code=404, detail=f"Position {position_id} not found")
        allow_net = (not cfg.public_mode) or is_admin
        exit_price = (
            payload.exit_price
            or _resolve_latest_price(pos.symbol, allow_network=allow_net)
            or pos.current_price
        )
        trade = broker.close_position(position_id, exit_price, reason=payload.reason)
        return {"trade": trade.to_dict(), "summary": broker.summary().to_dict()}

    @router.post("/mark-to-market")
    def mark_to_market(
        request: Request,
        req: MarkToMarketRequest | None = None,
    ) -> dict[str, Any]:
        broker, is_admin = _resolve_broker(request)
        payload = req or MarkToMarketRequest()
        prices = dict(payload.prices or {})
        summary = broker.summary()
        missing = [p.symbol for p in summary.positions if p.symbol not in prices]
        allow_net = payload.allow_network and ((not cfg.public_mode) or is_admin)
        if missing and allow_net:
            try:
                tickers = BinanceSpotClient().tickers()
                for sym in missing:
                    if sym in tickers and tickers[sym].last_price > 0:
                        prices[sym] = tickers[sym].last_price
            except Exception:
                pass
        for sym in missing:
            if sym not in prices:
                resolved = _resolve_latest_price(sym, allow_network=False)
                if resolved:
                    prices[sym] = resolved

        closed = broker.mark_to_market(prices, trigger_stops=payload.trigger_stops)
        return {
            "closed_trades": [t.to_dict() for t in closed],
            "summary": broker.summary().to_dict(),
        }

    @router.post("/stop")
    def toggle_stop(req: StopToggleRequest, request: Request) -> dict[str, Any]:
        broker, _ = _resolve_broker(request)
        stopped = broker.set_stopped(req.stopped)
        return {"stopped": stopped, "summary": broker.summary().to_dict()}

    @router.post("/reset")
    def reset_account(req: ResetAccountRequest, request: Request) -> dict[str, Any]:
        if not req.confirm:
            raise HTTPException(status_code=400, detail="Reset requires confirm=true")
        broker, _ = _resolve_broker(request)
        summary = broker.reset(initial_equity_usd=req.initial_equity_usd)
        return {"summary": summary.to_dict()}

    return router
