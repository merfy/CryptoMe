"""仓位计划（委托给 crypto_core.risk）。"""

from __future__ import annotations

from crypto_core.risk import (
    BINDING_FULL,
    BINDING_LIQUIDITY,
    BINDING_POSITION_CAP,
    BINDING_RISK,
    PositionPlan,
    plan_position as _core_plan_position,
    position_notional as _core_position_notional,
)
from projects.single_coin_ta.config import settings


def plan_position(
    symbol: str,
    entry_price: float | None,
    stop_price: float | None,
    *,
    equity_usd: float = settings.PLAN_EQUITY_USD,
    risk_pct: float = settings.PLAN_RISK_PER_TRADE_PCT,
    max_position_pct: float = settings.PLAN_MAX_POSITION_PCT,
    open_positions: int = 0,
    max_positions: int = settings.PLAN_MAX_POSITIONS,
    liquidity_cap_usd: float | None = settings.DEPTH_PROBE_NOTIONAL_USD,
) -> PositionPlan | None:
    return _core_plan_position(
        symbol,
        entry_price,
        stop_price,
        equity_usd=equity_usd,
        risk_pct=risk_pct,
        max_position_pct=max_position_pct,
        open_positions=open_positions,
        max_positions=max_positions,
        liquidity_cap_usd=liquidity_cap_usd,
    )


def position_notional(
    entry_price: float,
    stop_price: float,
    *,
    equity_usd: float = settings.PLAN_EQUITY_USD,
    risk_pct: float = settings.PLAN_RISK_PER_TRADE_PCT,
    max_position_pct: float = settings.PLAN_MAX_POSITION_PCT,
    liquidity_cap_usd: float | None = settings.DEPTH_PROBE_NOTIONAL_USD,
) -> float:
    return _core_position_notional(
        entry_price,
        stop_price,
        equity_usd=equity_usd,
        risk_pct=risk_pct,
        max_position_pct=max_position_pct,
        liquidity_cap_usd=liquidity_cap_usd,
    )


__all__ = [
    "BINDING_FULL",
    "BINDING_LIQUIDITY",
    "BINDING_POSITION_CAP",
    "BINDING_RISK",
    "PositionPlan",
    "plan_position",
    "position_notional",
]
