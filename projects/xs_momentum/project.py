"""Cross-Sectional Momentum subproject registration and FastAPI router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from crypto_core.registry import ResearchProject, StrategyMeta
from projects.xs_momentum import config, service, validation


class XsBacktestRequest(BaseModel):
    start_date: str = config.DEFAULT_START_DATE
    rebalance_days: int = Field(default=config.REBALANCE_DAYS, ge=1, le=30)
    top_k: int = Field(default=config.TOP_K, ge=1, le=10)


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
    router = APIRouter(tags=["xs-momentum"])

    @router.get("/rankings")
    def get_rankings(
        top_n: int = Query(default=config.UNIVERSE_TOP_N, ge=5, le=50),
        top_k: int = Query(default=config.TOP_K, ge=1, le=10),
    ) -> dict[str, Any]:
        return service.compute_rankings(top_n=top_n, top_k=top_k)

    @router.post("/backtest")
    def run_backtest(req: XsBacktestRequest | None = None) -> dict[str, Any]:
        payload = req or XsBacktestRequest()
        return service.run_backtest(
            start_date=payload.start_date,
            rebalance_days=payload.rebalance_days,
            top_k=payload.top_k,
        )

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
    id="xs-momentum",
    title="横截面动量轮动",
    subtitle="XS Momentum Rotation",
    category="组合策略",
    description="周度横截面风险调整动量排序 + BTC 市场闸门 + 波动率倒数配权。",
    status=_status,  # type: ignore[arg-type]
    route_prefix="/api/projects/xs-momentum",
    ui_path="/xs-momentum",
    order=40,
    ui_mode="strategy_lab",
    lab_kind="portfolio",
    strategies=(
        StrategyMeta(
            id="xs_momentum_v1",
            name="横截面动量周度轮动",
            version="v1.0",
            status=_status,  # type: ignore[arg-type]
            summary="Top 20 动态成交额池按 7d/14d/30d 风险调整动量轮动 Top 4，叠加 BTC SMA50/200 仓位闸门。",
            validation_passed=_passed,
            gates=_gates,
        ),
    ),
    router_factory=build_router,
)
