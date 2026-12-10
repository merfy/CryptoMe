"""Broker interface and execution data contracts."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class OrderIntent:
    symbol: str
    side: str  # "buy"
    notional_usd: float
    price: float
    stop_price: float | None = None
    source_project: str = "manual"
    strategy_id: str = "manual"
    notes: str = ""


@dataclass(frozen=True)
class Position:
    id: int
    symbol: str
    side: str
    quantity: float
    entry_price: float
    current_price: float
    stop_price: float | None
    notional_usd: float
    unrealized_pnl_usd: float
    source_project: str
    strategy_id: str
    opened_at: str
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TradeRecord:
    id: int
    symbol: str
    side: str
    quantity: float
    entry_price: float
    exit_price: float
    realized_pnl_usd: float
    fee_usd: float
    r_multiple: float | None
    source_project: str
    strategy_id: str
    opened_at: str
    closed_at: str
    close_reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EquityPoint:
    timestamp: str
    equity_usd: float
    cash_usd: float
    unrealized_pnl_usd: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class OrderResult:
    accepted: bool
    message: str
    position: Position | None = None
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = {
            "accepted": self.accepted,
            "message": self.message,
            "reasons": list(self.reasons),
            "position": self.position.to_dict() if self.position else None,
        }
        return data


@dataclass(frozen=True)
class AccountSummary:
    initial_equity_usd: float
    cash_usd: float
    equity_usd: float
    realized_pnl_usd: float
    unrealized_pnl_usd: float
    daily_realized_pnl_usd: float
    open_positions_count: int
    open_risk_usd: float
    stopped: bool
    live_unlocked: bool
    positions: tuple[Position, ...]
    guardrails: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial_equity_usd": self.initial_equity_usd,
            "cash_usd": self.cash_usd,
            "equity_usd": self.equity_usd,
            "realized_pnl_usd": self.realized_pnl_usd,
            "unrealized_pnl_usd": self.unrealized_pnl_usd,
            "daily_realized_pnl_usd": self.daily_realized_pnl_usd,
            "open_positions_count": self.open_positions_count,
            "open_risk_usd": self.open_risk_usd,
            "stopped": self.stopped,
            "live_unlocked": self.live_unlocked,
            "positions": [p.to_dict() for p in self.positions],
            "guardrails": self.guardrails,
        }


class Broker(Protocol):
    def summary(self) -> AccountSummary: ...
    def submit_order(self, intent: OrderIntent) -> OrderResult: ...
    def close_position(self, position_id: int, exit_price: float, reason: str = "manual") -> TradeRecord: ...
    def list_trades(self, limit: int = 100) -> list[TradeRecord]: ...
    def equity_curve(self, limit: int = 200) -> list[EquityPoint]: ...
