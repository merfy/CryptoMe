"""TSMOM Ensemble subproject registration and FastAPI router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from crypto_core.registry import ResearchProject, StrategyMeta
from projects.tsmom_ensemble import config, service, validation


class TsmomBacktestRequest(BaseModel):
    start_date: str = config.DEFAULT_START_DATE
    target_vol: float = Field(default=config.DEFAULT_TARGET_VOL, gt=0.05, le=1.0)
    top_n: int = Field(default=config.UNIVERSE_TOP_N, ge=3, le=50)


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
    router = APIRouter(tags=["tsmom-ensemble"])

    @router.get("/signals")
    def get_signals(
        target_vol: float = Query(default=config.DEFAULT_TARGET_VOL, gt=0.05, le=1.0),
        top_n: int = Query(default=config.UNIVERSE_TOP_N, ge=3, le=50),
    ) -> dict[str, Any]:
        return service.compute_current_signals(target_vol=target_vol, top_n=top_n)

    @router.post("/backtest")
    def run_backtest(req: TsmomBacktestRequest | None = None) -> dict[str, Any]:
        payload = req or TsmomBacktestRequest()
        return service.run_backtest(
            start_date=payload.start_date,
            target_vol=payload.target_vol,
            top_n=payload.top_n,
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
    id="tsmom-ensemble",
    title="多周期趋势集成",
    subtitle="TSMOM Ensemble + Vol Target",
    category="组合策略",
    description="固定 4 组几何 EMA 集成得分 + 20 日波动率目标定仓 + 动态成交额 Top15 币池。",
    status=_status,  # type: ignore[arg-type]
    route_prefix="/api/projects/tsmom-ensemble",
    ui_path="/tsmom",
    order=30,
    ui_mode="strategy_lab",
    lab_kind="portfolio",
    strategies=(
        StrategyMeta(
            id="tsmom_ensemble_v1",
            name="多周期趋势集成",
            version="v1.0",
            status=_status,  # type: ignore[arg-type]
            summary="EMA(8/24, 16/48, 32/96, 64/192) 等权集成 + 20d 波动率目标缩放，动态 Top15 成交额币池。",
            validation_passed=_passed,
            gates=_gates,
        ),
    ),
    router_factory=build_router,
)
