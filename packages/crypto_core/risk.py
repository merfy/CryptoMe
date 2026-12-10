"""Unified risk-budget position sizing shared across scanner and TA strategies."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import fmean
from typing import Sequence

BINDING_RISK = "风险预算"
BINDING_POSITION_CAP = "单币上限"
BINDING_LIQUIDITY = "盘口上限"
BINDING_FULL = "组合已满"

DEFAULT_EQUITY_USD = 100_000.0
DEFAULT_RISK_PER_TRADE_PCT = 0.5
DEFAULT_MAX_POSITION_PCT = 10.0
DEFAULT_MAX_POSITIONS = 3
DEFAULT_STOP_LOSS_PCT = 8.0
DEFAULT_LIQUIDITY_CAP_USD = 10_000.0
DEFAULT_ENTRY_LADDER: tuple[float | None, ...] = (None, 3.0, 5.0)
DEFAULT_TAKER_FEE_PCT = 0.1
DEFAULT_SLIPPAGE_PCT = 0.05
DEFAULT_ROUND_TRIP_COST_PCT = 2 * (DEFAULT_TAKER_FEE_PCT + DEFAULT_SLIPPAGE_PCT)


@dataclass(frozen=True)
class Tranche:
    """Single order tranche in a laddered entry plan."""

    label: str
    price: float
    notional_usd: float
    quantity: float


@dataclass(frozen=True)
class EntryPlan:
    symbol: str
    base_price: float
    average_entry: float
    stop_price: float
    risk_usd: float
    notional_usd: float
    binding: str
    tranches: tuple[Tranche, ...]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class PositionPlan:
    symbol: str
    entry_price: float
    stop_price: float
    stop_distance_pct: float
    risk_usd: float
    notional_usd: float
    quantity: float
    binding: str
    notes: tuple[str, ...]


def ladder_prices(
    base_price: float,
    ladder: Sequence[float | None] = DEFAULT_ENTRY_LADDER,
) -> list[tuple[str, float]]:
    return [
        ("市价", base_price)
        if pct is None
        else (f"挂 -{pct:g}%", base_price * (1 - pct / 100))
        for pct in ladder
    ]


def plan_entry(
    symbol: str,
    base_price: float | None,
    *,
    equity_usd: float = DEFAULT_EQUITY_USD,
    risk_pct: float = DEFAULT_RISK_PER_TRADE_PCT,
    stop_pct: float = DEFAULT_STOP_LOSS_PCT,
    max_position_pct: float = DEFAULT_MAX_POSITION_PCT,
    open_positions: int = 0,
    max_positions: int = DEFAULT_MAX_POSITIONS,
    liquidity_cap_usd: float | None = DEFAULT_LIQUIDITY_CAP_USD,
    ladder: Sequence[float | None] = DEFAULT_ENTRY_LADDER,
) -> EntryPlan | None:
    """Risk-budget tranched entry sizing (default 1/3 market + 1/3 -3% + 1/3 -5%)."""
    if not base_price or base_price <= 0 or equity_usd <= 0 or stop_pct <= 0:
        return None

    levels = ladder_prices(base_price, ladder)
    average_entry = fmean(price for _, price in levels)
    stop_price = average_entry * (1 - stop_pct / 100)
    risk_budget_usd = equity_usd * risk_pct / 100
    stop_distance = average_entry - stop_price

    notes: list[str] = []
    if open_positions >= max_positions:
        notes.append(
            f"已有 {open_positions} 笔在手上（上限 {max_positions} 笔），先别开新的——"
            f"候选之间高度相关，同时持多只等于把同一个方向放大"
        )
        return EntryPlan(
            symbol=symbol,
            base_price=base_price,
            average_entry=average_entry,
            stop_price=stop_price,
            risk_usd=0.0,
            notional_usd=0.0,
            binding=BINDING_FULL,
            tranches=tuple(Tranche(label, price, 0.0, 0.0) for label, price in levels),
            notes=tuple(notes),
        )

    notional = risk_budget_usd / (stop_distance / average_entry)
    binding = BINDING_RISK
    position_cap = equity_usd * max_position_pct / 100
    if notional > position_cap:
        notional = position_cap
        binding = BINDING_POSITION_CAP
    if liquidity_cap_usd and notional > liquidity_cap_usd:
        notional = liquidity_cap_usd
        binding = BINDING_LIQUIDITY
    if binding != BINDING_RISK:
        notes.append(
            f"按风险预算能上 {risk_budget_usd / (stop_distance / average_entry):,.0f} USDT，"
            f"被「{binding}」压到 {notional:,.0f} USDT"
        )

    share = notional / len(levels)
    tranches = tuple(Tranche(label, price, share, share / price) for label, price in levels)
    notes.append(
        f"止损距离 {stop_pct:g}%（从均价算），打满亏损 = {notional * stop_distance / average_entry:,.0f} USDT"
    )
    if open_positions:
        notes.append(
            f"手上已有 {open_positions} 笔，组合总风险约 "
            f"{(open_positions + 1) * equity_usd * risk_pct / 100:,.0f} USDT"
        )
    return EntryPlan(
        symbol=symbol,
        base_price=base_price,
        average_entry=average_entry,
        stop_price=stop_price,
        risk_usd=notional * stop_distance / average_entry,
        notional_usd=notional,
        binding=binding,
        tranches=tranches,
        notes=tuple(notes),
    )


def plan_position(
    symbol: str,
    entry_price: float | None,
    stop_price: float | None,
    *,
    equity_usd: float = DEFAULT_EQUITY_USD,
    risk_pct: float = DEFAULT_RISK_PER_TRADE_PCT,
    max_position_pct: float = DEFAULT_MAX_POSITION_PCT,
    open_positions: int = 0,
    max_positions: int = DEFAULT_MAX_POSITIONS,
    liquidity_cap_usd: float | None = DEFAULT_LIQUIDITY_CAP_USD,
) -> PositionPlan | None:
    """Risk-budget position sizing when both entry and stop prices are known."""
    if not entry_price or entry_price <= 0 or equity_usd <= 0 or risk_pct <= 0:
        return None
    if stop_price is None or stop_price <= 0 or stop_price >= entry_price:
        return None

    stop_distance_pct = (entry_price - stop_price) / entry_price * 100.0
    risk_budget_usd = equity_usd * risk_pct / 100.0
    theoretical = risk_budget_usd / (stop_distance_pct / 100.0)

    notes: list[str] = []
    if open_positions >= max_positions:
        notes.append(
            f"已有 {open_positions} 笔在手上（上限 {max_positions} 笔），先别开新的——"
            f"候选之间高度相关，同时持多只等于把同一个方向放大"
        )
        return PositionPlan(
            symbol=symbol,
            entry_price=entry_price,
            stop_price=stop_price,
            stop_distance_pct=stop_distance_pct,
            risk_usd=0.0,
            notional_usd=0.0,
            quantity=0.0,
            binding=BINDING_FULL,
            notes=tuple(notes),
        )

    notional = theoretical
    binding = BINDING_RISK
    position_cap = equity_usd * max_position_pct / 100.0
    if notional > position_cap:
        notional = position_cap
        binding = BINDING_POSITION_CAP
    if liquidity_cap_usd and notional > liquidity_cap_usd:
        notional = liquidity_cap_usd
        binding = BINDING_LIQUIDITY
    if binding != BINDING_RISK:
        notes.append(
            f"按风险预算能上 {theoretical:,.0f} USDT，被「{binding}」压到 {notional:,.0f} USDT"
        )

    notes.append(
        f"止损距离 {stop_distance_pct:.2f}%（{(entry_price - stop_price):,.8g}），"
        f"打满亏损 = {notional * stop_distance_pct / 100.0:,.0f} USDT"
    )
    if open_positions:
        notes.append(
            f"手上已有 {open_positions} 笔，组合总风险约 "
            f"{(open_positions + 1) * equity_usd * risk_pct / 100:,.0f} USDT"
        )

    return PositionPlan(
        symbol=symbol,
        entry_price=entry_price,
        stop_price=stop_price,
        stop_distance_pct=stop_distance_pct,
        risk_usd=notional * stop_distance_pct / 100.0,
        notional_usd=notional,
        quantity=notional / entry_price,
        binding=binding,
        notes=tuple(notes),
    )


def position_notional(
    entry_price: float,
    stop_price: float,
    *,
    equity_usd: float = DEFAULT_EQUITY_USD,
    risk_pct: float = DEFAULT_RISK_PER_TRADE_PCT,
    max_position_pct: float = DEFAULT_MAX_POSITION_PCT,
    liquidity_cap_usd: float | None = DEFAULT_LIQUIDITY_CAP_USD,
) -> float:
    plan = plan_position(
        "",
        entry_price,
        stop_price,
        equity_usd=equity_usd,
        risk_pct=risk_pct,
        max_position_pct=max_position_pct,
        liquidity_cap_usd=liquidity_cap_usd,
    )
    return 0.0 if plan is None else plan.notional_usd
