"""Hard risk guardrails and emergency STOP kill-switch for paper and live execution."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from crypto_core.paths import TRADING_DATA_DIR

LIVE_CONFIRM_PHRASE = "I accept the risk of trading real money"


@dataclass(frozen=True)
class RiskConfig:
    max_positions: int = 3
    max_position_pct: float = 10.0
    max_daily_loss_pct: float = 3.0
    stop_file_path: Path = TRADING_DATA_DIR / "STOP"
    live_enabled: bool = False
    live_confirm_phrase: str = ""

    @classmethod
    def from_env(cls, stop_file_path: Path | None = None) -> "RiskConfig":
        return cls(
            max_positions=int(os.environ.get("CRYPTOME_MAX_POSITIONS", "3")),
            max_position_pct=float(os.environ.get("CRYPTOME_MAX_POSITION_PCT", "10.0")),
            max_daily_loss_pct=float(os.environ.get("CRYPTOME_MAX_DAILY_LOSS_PCT", "3.0")),
            stop_file_path=stop_file_path or (TRADING_DATA_DIR / "STOP"),
            live_enabled=os.environ.get("CRYPTOME_LIVE_MODE", "").lower() == "live",
            live_confirm_phrase=os.environ.get("CRYPTOME_LIVE_CONFIRM", ""),
        )


class RiskGuardrails:
    def __init__(self, config: RiskConfig | None = None) -> None:
        self.config = config or RiskConfig()

    def is_stopped(self) -> bool:
        return self.config.stop_file_path.exists()

    def set_stopped(self, stopped: bool) -> bool:
        self.config.stop_file_path.parent.mkdir(parents=True, exist_ok=True)
        if stopped:
            self.config.stop_file_path.write_text("STOP\n", encoding="utf-8")
        elif self.config.stop_file_path.exists():
            self.config.stop_file_path.unlink()
        return self.is_stopped()

    def is_live_unlocked(self) -> bool:
        return (
            self.config.live_enabled
            and self.config.live_confirm_phrase.strip() == LIVE_CONFIRM_PHRASE
        )

    def check_open_order(
        self,
        *,
        symbol: str,
        notional_usd: float,
        equity_usd: float,
        open_positions_count: int,
        open_symbols: set[str],
        daily_realized_pnl_usd: float,
        cash_usd: float,
        stopped_override: bool | None = None,
    ) -> tuple[bool, list[str]]:
        reasons: list[str] = []

        is_stopped = self.is_stopped() if stopped_override is None else stopped_override
        if is_stopped:
            reasons.append("紧急停止开关已激活（STOP 文件存在）")

        if notional_usd <= 0:
            reasons.append("下单金额必须大于 0")
        if equity_usd <= 0:
            reasons.append("账户净值必须大于 0")
        if notional_usd > cash_usd:
            reasons.append(f"可用资金不足：需要 ${notional_usd:,.2f}，可用 ${cash_usd:,.2f}")

        if symbol.upper() in open_symbols:
            reasons.append(f"已有 {symbol.upper()} 持仓，暂不允许同币重复开仓")

        if open_positions_count >= self.config.max_positions:
            reasons.append(
                f"已达最大同时持仓数（{open_positions_count}/{self.config.max_positions}）"
            )

        if equity_usd > 0:
            max_notional = equity_usd * self.config.max_position_pct / 100.0
            if notional_usd > max_notional + 1e-6:
                reasons.append(
                    f"单笔仓位 ${notional_usd:,.2f} 超过上限 {self.config.max_position_pct:g}%（${max_notional:,.2f}）"
                )
            max_daily_loss = equity_usd * self.config.max_daily_loss_pct / 100.0
            if daily_realized_pnl_usd <= -max_daily_loss:
                reasons.append(
                    f"今日已实现亏损 ${abs(daily_realized_pnl_usd):,.2f} 触发单日熔断线（-${max_daily_loss:,.2f}）"
                )

        return (len(reasons) == 0, reasons)
