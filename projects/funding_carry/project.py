"""Funding Carry subproject registration and FastAPI router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from crypto_core.registry import ResearchProject, StrategyMeta
from projects.funding_carry import config, service, validation
from projects.funding_carry.client import FundingClient


class CarryBacktestRequest(BaseModel):
    start_date: str = "2020-01-01"
    max_positions: int = Field(default=config.MAX_POSITIONS, ge=1, le=15)
    enter_ann_7d: float = Field(default=config.ENTER_ANN_7D_PCT, ge=0.0, le=100.0)
    exit_ann_7d: float = Field(default=config.EXIT_ANN_7D_PCT, ge=-50.0, le=50.0)


def _current_meta() -> tuple[str, bool | None, tuple[dict[str, Any], ...]]:
    saved = validation.load_saved_validation()
    if saved is None:
        return "research_active", None, ()
    return (
        saved.get("status", "research_failed"),
        bool(saved.get("passed")),
        tuple(saved.get("gates", [])),
    )


def build_router() -> APIRouter:
    router = APIRouter(tags=["funding-carry"])

    @router.get("/opportunities")
    def get_opportunities(live: bool = Query(default=True)) -> dict[str, Any]:
        return service.compute_opportunities(allow_live_premium=live)

    @router.post("/sync")
    def sync_funding() -> dict[str, Any]:
        counts = FundingClient().sync_all()
        return {"synced": counts, "total_records": sum(counts.values())}

    @router.post("/backtest")
    def run_backtest(req: CarryBacktestRequest | None = None) -> dict[str, Any]:
        payload = req or CarryBacktestRequest()
        bt = service.run_backtest(
            start_date=payload.start_date,
            max_positions=payload.max_positions,
            enter_ann_7d=payload.enter_ann_7d,
            exit_ann_7d=payload.exit_ann_7d,
        )
        bt.pop("raw_curve", None)
        return bt

    @router.get("/validation")
    def get_validation(refresh: bool = Query(default=False)) -> dict[str, Any]:
        if not refresh:
            saved = validation.load_saved_validation()
            if saved is not None:
                return saved
        return validation.run_validation(save=True)

    return router


_status, _passed, _gates = _current_meta()

PROJECT = ResearchProject(
    id="funding-carry",
    title="资金费率套利",
    subtitle="Funding Carry & Crowding",
    category="套利与风控",
    description="1x Delta 中性现货+永续资金费率套利研究，附实时基差与多空拥挤度监控。",
    status=_status,  # type: ignore[arg-type]
    route_prefix="/api/projects/funding-carry",
    ui_path="/funding-carry",
    order=50,
    strategies=(
        StrategyMeta(
            id="funding_carry_v1",
            name="资金费率 Delta 中性套利",
            version="v1.0",
            status=_status,  # type: ignore[arg-type]
            summary="15 主流永续池按 3d/7d 年化费率门限进出，50% 现货 + 50% 1x 永续空头中性吃息。",
            validation_passed=_passed,
            gates=_gates,
        ),
    ),
    router_factory=build_router,
)
