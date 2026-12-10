"""Single Coin TA subproject registration and FastAPI router."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from crypto_core.market_data import list_cached_symbols
from crypto_core.models import SNAPSHOT_NAME_RE
from crypto_core.paths import MARKET_DATA_DIR, TA_DATA_DIR
from crypto_core.registry import ResearchProject
from projects.single_coin_ta import strategies


class ReplayRequest(BaseModel):
    strategy: str = "donchian_v01"
    symbols: list[str] | None = None
    start_date: str | None = "2021-01-01"
    limit_trades: int = 200


def _load_latest_signals() -> list[dict[str, Any]]:
    signals_dir = TA_DATA_DIR / "signals"
    if not signals_dir.is_dir():
        return []
    latest: list[dict[str, Any]] = []
    for sym_dir in sorted(signals_dir.iterdir()):
        if not sym_dir.is_dir():
            continue
        files = sorted(
            (p for p in sym_dir.glob("*.json") if SNAPSHOT_NAME_RE.match(p.stem)),
            reverse=True,
        )
        if not files:
            continue
        try:
            payload = json.loads(files[0].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and payload.get("symbol"):
            latest.append(payload)
    latest.sort(key=lambda item: float(item.get("as_of_ms") or 0), reverse=True)
    return latest


def build_router() -> APIRouter:
    router = APIRouter(tags=["single-coin-ta"])

    @router.get("/strategies")
    def get_strategies() -> dict[str, Any]:
        return {
            "items": [item.to_dict() for item in strategies.STRATEGIES],
            "research_note": "当前已注册策略均未通过预注册统计门限，仅作研究与复盘工具，严禁直接接入自动实盘。",
        }

    @router.get("/symbols")
    def get_symbols() -> dict[str, Any]:
        cached = list_cached_symbols("1d", MARKET_DATA_DIR)
        return {"symbols": cached, "total": len(cached)}

    @router.get("/signals")
    def get_signals() -> dict[str, Any]:
        items = _load_latest_signals()
        return {"items": items, "total": len(items)}

    @router.get("/analyze/{symbol}")
    def analyze(
        symbol: str,
        strategy: str = Query(default="donchian_v01"),
        limit: int = Query(default=240, ge=30, le=1500),
        live: bool = Query(default=False),
    ) -> dict[str, Any]:
        try:
            return strategies.analyze_symbol(
                symbol,
                strategy_id=strategy,
                limit=limit,
                allow_network=live,
            )
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/replay")
    def replay(req: ReplayRequest) -> dict[str, Any]:
        try:
            return strategies.run_replay(
                strategy_id=req.strategy,
                symbols=req.symbols,
                start_date=req.start_date,
                limit_trades=req.limit_trades,
            )
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router


PROJECT = ResearchProject(
    id="single-coin-ta",
    title="单币技术面实验室",
    subtitle="Single Coin TA Research Lab",
    category="策略研究",
    description="多策略日线研究与 point-in-time 回放实验室（含预注册验证门限追踪）。",
    status="research_failed",
    route_prefix="/api/projects/single-coin-ta",
    ui_path="/ta",
    order=20,
    ui_mode="strategy_lab",
    lab_kind="single_coin",
    strategies=strategies.STRATEGIES,
    router_factory=build_router,
)
