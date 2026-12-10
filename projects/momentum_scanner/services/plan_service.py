"""入场计划与仓位（委托给 crypto_core.risk）。"""

from __future__ import annotations

from crypto_core.risk import (
    BINDING_FULL,
    BINDING_LIQUIDITY,
    BINDING_POSITION_CAP,
    BINDING_RISK,
    EntryPlan,
    Tranche,
    ladder_prices as _core_ladder_prices,
    plan_entry as _core_plan_entry,
)
from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services.backtest_service import ENTRY_LADDER


def ladder_prices(base_price: float) -> list[tuple[str, float]]:
    return _core_ladder_prices(base_price, ladder=ENTRY_LADDER)


def plan_entry(
    symbol: str,
    base_price: float | None,
    *,
    equity_usd: float = settings.PLAN_EQUITY_USD,
    risk_pct: float = settings.PLAN_RISK_PER_TRADE_PCT,
    stop_pct: float = settings.PLAN_STOP_LOSS_PCT,
    max_position_pct: float = settings.PLAN_MAX_POSITION_PCT,
    open_positions: int = 0,
    max_positions: int = settings.PLAN_MAX_POSITIONS,
    liquidity_cap_usd: float | None = settings.DEPTH_PROBE_NOTIONAL_USD,
) -> EntryPlan | None:
    return _core_plan_entry(
        symbol,
        base_price,
        equity_usd=equity_usd,
        risk_pct=risk_pct,
        stop_pct=stop_pct,
        max_position_pct=max_position_pct,
        open_positions=open_positions,
        max_positions=max_positions,
        liquidity_cap_usd=liquidity_cap_usd,
        ladder=ENTRY_LADDER,
    )


__all__ = [
    "BINDING_FULL",
    "BINDING_LIQUIDITY",
    "BINDING_POSITION_CAP",
    "BINDING_RISK",
    "EntryPlan",
    "Tranche",
    "ladder_prices",
    "plan_entry",
]
