"""SQLite-backed paper trading broker with transaction costs, risk guardrails, and user isolation."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from crypto_core.execution.broker import (
    AccountSummary,
    EquityPoint,
    OrderIntent,
    OrderResult,
    Position,
    TradeRecord,
)
from crypto_core.execution.guardrails import RiskConfig, RiskGuardrails
from crypto_core.paths import TRADING_DATA_DIR
from crypto_core.risk import DEFAULT_SLIPPAGE_PCT, DEFAULT_TAKER_FEE_PCT

DEFAULT_PAPER_EQUITY_USD = 10_000.0
DEFAULT_USER_ID = "local"


class LiveBrokerNotConfiguredError(RuntimeError):
    """Raised when live trading is requested without explicit confirmation or exchange adapter."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today_prefix() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def _trade_from_row(row: sqlite3.Row) -> TradeRecord:
    payload = {k: row[k] for k in row.keys() if k != "user_id"}
    return TradeRecord(**payload)


class PaperBroker:
    """Persistent SQLite WAL paper trading ledger isolated by user_id."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        user_id: str = DEFAULT_USER_ID,
        initial_equity_usd: float = DEFAULT_PAPER_EQUITY_USD,
        fee_pct: float = DEFAULT_TAKER_FEE_PCT,
        slippage_pct: float = DEFAULT_SLIPPAGE_PCT,
        guardrails: RiskGuardrails | None = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path else TRADING_DATA_DIR / "paper_trading.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.user_id = (user_id or DEFAULT_USER_ID).strip() or DEFAULT_USER_ID
        self.initial_equity_usd = initial_equity_usd
        self.fee_pct = fee_pct
        self.slippage_pct = slippage_pct
        self.guardrails = guardrails or RiskGuardrails(
            RiskConfig(stop_file_path=self.db_path.parent / "STOP")
        )
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS user_accounts (
                    user_id TEXT PRIMARY KEY,
                    initial_equity_usd REAL NOT NULL,
                    cash_usd REAL NOT NULL,
                    realized_pnl_usd REAL NOT NULL,
                    stopped INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'local',
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    current_price REAL NOT NULL,
                    stop_price REAL,
                    notional_usd REAL NOT NULL,
                    entry_fee_usd REAL NOT NULL,
                    source_project TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    opened_at TEXT NOT NULL,
                    notes TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'local',
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL NOT NULL,
                    realized_pnl_usd REAL NOT NULL,
                    fee_usd REAL NOT NULL,
                    r_multiple REAL,
                    source_project TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    opened_at TEXT NOT NULL,
                    closed_at TEXT NOT NULL,
                    close_reason TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS equity_curve (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'local',
                    timestamp TEXT NOT NULL,
                    equity_usd REAL NOT NULL,
                    cash_usd REAL NOT NULL,
                    unrealized_pnl_usd REAL NOT NULL
                );
                """
            )
            _ensure_column(conn, "positions", "user_id", "TEXT NOT NULL DEFAULT 'local'")
            _ensure_column(conn, "trades", "user_id", "TEXT NOT NULL DEFAULT 'local'")
            _ensure_column(conn, "equity_curve", "user_id", "TEXT NOT NULL DEFAULT 'local'")
            conn.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_positions_user ON positions(user_id);
                CREATE INDEX IF NOT EXISTS idx_trades_user ON trades(user_id);
                CREATE INDEX IF NOT EXISTS idx_equity_user ON equity_curve(user_id);
                """
            )

            # One-time migration from legacy single-user `account` table
            legacy_tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='account'"
            ).fetchone()
            if legacy_tbl is not None:
                local_acc = conn.execute(
                    "SELECT user_id FROM user_accounts WHERE user_id = 'local'"
                ).fetchone()
                if local_acc is None:
                    leg_row = conn.execute("SELECT * FROM account WHERE id = 1").fetchone()
                    if leg_row is not None:
                        conn.execute(
                            """
                            INSERT INTO user_accounts (
                                user_id, initial_equity_usd, cash_usd, realized_pnl_usd, stopped, updated_at
                            ) VALUES ('local', ?, ?, ?, 0, ?)
                            """,
                            (
                                float(leg_row["initial_equity_usd"]),
                                float(leg_row["cash_usd"]),
                                float(leg_row["realized_pnl_usd"]),
                                str(leg_row["updated_at"]),
                            ),
                        )

            acc_row = conn.execute(
                "SELECT user_id FROM user_accounts WHERE user_id = ?",
                (self.user_id,),
            ).fetchone()
            now = _now_iso()
            if acc_row is None:
                conn.execute(
                    """
                    INSERT INTO user_accounts (
                        user_id, initial_equity_usd, cash_usd, realized_pnl_usd, stopped, updated_at
                    ) VALUES (?, ?, ?, 0.0, 0, ?)
                    """,
                    (self.user_id, self.initial_equity_usd, self.initial_equity_usd, now),
                )
            has_eq = conn.execute(
                "SELECT 1 FROM equity_curve WHERE user_id = ? LIMIT 1",
                (self.user_id,),
            ).fetchone()
            if has_eq is None:
                conn.execute(
                    """
                    INSERT INTO equity_curve (user_id, timestamp, equity_usd, cash_usd, unrealized_pnl_usd)
                    VALUES (?, ?, ?, ?, 0.0)
                    """,
                    (self.user_id, now, self.initial_equity_usd, self.initial_equity_usd),
                )

    def _positions_from_conn(self, conn: sqlite3.Connection) -> list[Position]:
        rows = conn.execute(
            "SELECT * FROM positions WHERE user_id = ? ORDER BY id DESC",
            (self.user_id,),
        ).fetchall()
        out: list[Position] = []
        for row in rows:
            unrealized = (row["current_price"] - row["entry_price"]) * row["quantity"]
            out.append(
                Position(
                    id=row["id"],
                    symbol=row["symbol"],
                    side=row["side"],
                    quantity=row["quantity"],
                    entry_price=row["entry_price"],
                    current_price=row["current_price"],
                    stop_price=row["stop_price"],
                    notional_usd=row["notional_usd"],
                    unrealized_pnl_usd=unrealized,
                    source_project=row["source_project"],
                    strategy_id=row["strategy_id"],
                    opened_at=row["opened_at"],
                    notes=row["notes"],
                )
            )
        return out

    def _daily_realized_pnl(self, conn: sqlite3.Connection) -> float:
        row = conn.execute(
            "SELECT COALESCE(SUM(realized_pnl_usd), 0.0) AS total "
            "FROM trades WHERE user_id = ? AND closed_at LIKE ?",
            (self.user_id, f"{_today_prefix()}%"),
        ).fetchone()
        return float(row["total"] or 0.0)

    def _record_equity_snapshot(self, conn: sqlite3.Connection) -> None:
        acc = conn.execute(
            "SELECT cash_usd FROM user_accounts WHERE user_id = ?",
            (self.user_id,),
        ).fetchone()
        positions = self._positions_from_conn(conn)
        market_value = sum(p.current_price * p.quantity for p in positions)
        unrealized = sum(p.unrealized_pnl_usd for p in positions)
        cash = float(acc["cash_usd"])
        conn.execute(
            "INSERT INTO equity_curve (user_id, timestamp, equity_usd, cash_usd, unrealized_pnl_usd) "
            "VALUES (?, ?, ?, ?, ?)",
            (self.user_id, _now_iso(), cash + market_value, cash, unrealized),
        )

    def is_stopped(self) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT stopped FROM user_accounts WHERE user_id = ?",
                (self.user_id,),
            ).fetchone()
            db_stopped = bool(row["stopped"]) if row is not None else False
        if self.user_id == DEFAULT_USER_ID:
            return db_stopped or self.guardrails.is_stopped()
        return db_stopped

    def set_stopped(self, stopped: bool) -> bool:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE user_accounts SET stopped = ?, updated_at = ? WHERE user_id = ?",
                (1 if stopped else 0, now, self.user_id),
            )
        if self.user_id == DEFAULT_USER_ID:
            self.guardrails.set_stopped(stopped)
        return self.is_stopped()

    def summary(self) -> AccountSummary:
        with self._connect() as conn:
            acc = conn.execute(
                "SELECT * FROM user_accounts WHERE user_id = ?",
                (self.user_id,),
            ).fetchone()
            positions = self._positions_from_conn(conn)
            daily_pnl = self._daily_realized_pnl(conn)

        cash = float(acc["cash_usd"])
        market_value = sum(p.current_price * p.quantity for p in positions)
        unrealized = sum(p.unrealized_pnl_usd for p in positions)
        equity = cash + market_value
        open_risk = sum(
            max(0.0, (p.entry_price - p.stop_price) * p.quantity)
            for p in positions
            if p.stop_price is not None and p.stop_price < p.entry_price
        )
        cfg = self.guardrails.config
        stopped = bool(acc["stopped"])
        if self.user_id == DEFAULT_USER_ID:
            stopped = stopped or self.guardrails.is_stopped()

        return AccountSummary(
            initial_equity_usd=float(acc["initial_equity_usd"]),
            cash_usd=cash,
            equity_usd=equity,
            realized_pnl_usd=float(acc["realized_pnl_usd"]),
            unrealized_pnl_usd=unrealized,
            daily_realized_pnl_usd=daily_pnl,
            open_positions_count=len(positions),
            open_risk_usd=open_risk,
            stopped=stopped,
            live_unlocked=self.guardrails.is_live_unlocked() if self.user_id == DEFAULT_USER_ID else False,
            positions=tuple(positions),
            guardrails={
                "max_positions": cfg.max_positions,
                "max_position_pct": cfg.max_position_pct,
                "max_daily_loss_pct": cfg.max_daily_loss_pct,
                "fee_pct": self.fee_pct,
                "slippage_pct": self.slippage_pct,
            },
        )

    def submit_order(self, intent: OrderIntent) -> OrderResult:
        if intent.side.lower() != "buy":
            return OrderResult(False, "当前模拟盘仅支持现货多头开仓（side='buy'）", reasons=("unsupported side",))
        if intent.price <= 0:
            return OrderResult(False, "下单价格必须大于 0", reasons=("invalid price",))

        symbol = intent.symbol.strip().upper()
        summary = self.summary()
        allowed, reasons = self.guardrails.check_open_order(
            symbol=symbol,
            notional_usd=intent.notional_usd,
            equity_usd=summary.equity_usd,
            open_positions_count=summary.open_positions_count,
            open_symbols={p.symbol for p in summary.positions},
            daily_realized_pnl_usd=summary.daily_realized_pnl_usd,
            cash_usd=summary.cash_usd,
            stopped_override=summary.stopped,
        )
        if not allowed:
            return OrderResult(False, f"风控拦截：{'; '.join(reasons)}", reasons=tuple(reasons))

        fill_price = intent.price * (1.0 + self.slippage_pct / 100.0)
        entry_fee = intent.notional_usd * self.fee_pct / 100.0
        net_notional = max(0.0, intent.notional_usd - entry_fee)
        quantity = net_notional / fill_price
        now = _now_iso()

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO positions (
                    user_id, symbol, side, quantity, entry_price, current_price, stop_price,
                    notional_usd, entry_fee_usd, source_project, strategy_id, opened_at, notes
                ) VALUES (?, ?, 'buy', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.user_id,
                    symbol,
                    quantity,
                    fill_price,
                    intent.price,
                    intent.stop_price,
                    intent.notional_usd,
                    entry_fee,
                    intent.source_project,
                    intent.strategy_id,
                    now,
                    intent.notes,
                ),
            )
            pos_id = cur.lastrowid
            conn.execute(
                "UPDATE user_accounts SET cash_usd = cash_usd - ?, updated_at = ? WHERE user_id = ?",
                (intent.notional_usd, now, self.user_id),
            )
            self._record_equity_snapshot(conn)
            positions = [p for p in self._positions_from_conn(conn) if p.id == pos_id]

        return OrderResult(
            accepted=True,
            message=f"模拟开仓成功：{symbol} @ {fill_price:.6g}（含滑点/手续费 ${entry_fee:.2f}）",
            position=positions[0] if positions else None,
        )

    def close_position(
        self,
        position_id: int,
        exit_price: float,
        reason: str = "manual",
    ) -> TradeRecord:
        if exit_price <= 0:
            raise ValueError("exit_price must be positive")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM positions WHERE id = ? AND user_id = ?",
                (position_id, self.user_id),
            ).fetchone()
            if row is None:
                raise KeyError(f"Position {position_id} not found")

            fill_exit = exit_price * (1.0 - self.slippage_pct / 100.0)
            gross_proceeds = row["quantity"] * fill_exit
            exit_fee = gross_proceeds * self.fee_pct / 100.0
            net_proceeds = gross_proceeds - exit_fee
            total_fee = float(row["entry_fee_usd"]) + exit_fee
            realized_pnl = net_proceeds - float(row["notional_usd"])

            r_multiple: float | None = None
            stop_price = row["stop_price"]
            if stop_price is not None and stop_price < row["entry_price"]:
                initial_risk = (row["entry_price"] - stop_price) * row["quantity"]
                if initial_risk > 0:
                    r_multiple = realized_pnl / initial_risk

            now = _now_iso()
            cur = conn.execute(
                """
                INSERT INTO trades (
                    user_id, symbol, side, quantity, entry_price, exit_price, realized_pnl_usd,
                    fee_usd, r_multiple, source_project, strategy_id, opened_at, closed_at, close_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.user_id,
                    row["symbol"],
                    row["side"],
                    row["quantity"],
                    row["entry_price"],
                    fill_exit,
                    realized_pnl,
                    total_fee,
                    r_multiple,
                    row["source_project"],
                    row["strategy_id"],
                    row["opened_at"],
                    now,
                    reason,
                ),
            )
            trade_id = cur.lastrowid
            conn.execute(
                "DELETE FROM positions WHERE id = ? AND user_id = ?",
                (position_id, self.user_id),
            )
            conn.execute(
                "UPDATE user_accounts SET cash_usd = cash_usd + ?, realized_pnl_usd = realized_pnl_usd + ?, updated_at = ? WHERE user_id = ?",
                (net_proceeds, realized_pnl, now, self.user_id),
            )
            self._record_equity_snapshot(conn)
            trade_row = conn.execute(
                "SELECT * FROM trades WHERE id = ? AND user_id = ?",
                (trade_id, self.user_id),
            ).fetchone()

        return _trade_from_row(trade_row)

    def mark_to_market(
        self,
        prices: Mapping[str, float],
        *,
        trigger_stops: bool = True,
    ) -> list[TradeRecord]:
        closed: list[TradeRecord] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM positions WHERE user_id = ?",
                (self.user_id,),
            ).fetchall()
            to_stop: list[tuple[int, float]] = []
            for row in rows:
                sym = row["symbol"]
                if sym not in prices or prices[sym] <= 0:
                    continue
                price = float(prices[sym])
                conn.execute(
                    "UPDATE positions SET current_price = ? WHERE id = ? AND user_id = ?",
                    (price, row["id"], self.user_id),
                )
                stop_price = row["stop_price"]
                if trigger_stops and stop_price is not None and price <= stop_price:
                    to_stop.append((row["id"], price))
            self._record_equity_snapshot(conn)

        for pos_id, price in to_stop:
            closed.append(self.close_position(pos_id, price, reason="stop_loss"))
        return closed

    def list_trades(self, limit: int = 100) -> list[TradeRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM trades WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (self.user_id, limit),
            ).fetchall()
        return [_trade_from_row(r) for r in rows]

    def equity_curve(self, limit: int = 200) -> list[EquityPoint]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT timestamp, equity_usd, cash_usd, unrealized_pnl_usd "
                "FROM equity_curve WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (self.user_id, limit),
            ).fetchall()
        return [EquityPoint(**dict(r)) for r in reversed(rows)]

    def reset(self, *, initial_equity_usd: float | None = None) -> AccountSummary:
        equity = initial_equity_usd if initial_equity_usd and initial_equity_usd > 0 else self.initial_equity_usd
        now = _now_iso()
        with self._connect() as conn:
            conn.execute("DELETE FROM positions WHERE user_id = ?", (self.user_id,))
            conn.execute("DELETE FROM trades WHERE user_id = ?", (self.user_id,))
            conn.execute("DELETE FROM equity_curve WHERE user_id = ?", (self.user_id,))
            conn.execute(
                "UPDATE user_accounts SET initial_equity_usd = ?, cash_usd = ?, realized_pnl_usd = 0.0, updated_at = ? WHERE user_id = ?",
                (equity, equity, now, self.user_id),
            )
            conn.execute(
                "INSERT INTO equity_curve (user_id, timestamp, equity_usd, cash_usd, unrealized_pnl_usd) VALUES (?, ?, ?, ?, 0.0)",
                (self.user_id, now, equity, equity),
            )
        return self.summary()
