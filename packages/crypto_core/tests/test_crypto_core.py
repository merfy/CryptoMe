from __future__ import annotations

from pathlib import Path

from crypto_core.execution import (
    OrderIntent,
    PaperBroker,
    RiskConfig,
    RiskGuardrails,
)
from crypto_core.indicators import atr, donchian_upper, rolling_change_pct, rvol50, sma
from crypto_core.market_data import load_cache, load_symbol_candles, write_cache
from crypto_core.models import Candle, closed_candles, parse_candles, to_ms
from crypto_core.risk import plan_entry, plan_position


def _sample_candles(n: int = 30) -> list[Candle]:
    base_ms = 1_700_000_000_000
    return [
        Candle(
            open_time_ms=base_ms + i * 86_400_000,
            open=100.0 + i,
            high=102.0 + i,
            low=99.0 + i,
            close=101.0 + i,
            volume=1000.0,
            quote_volume=100_000.0 + i * 1000.0,
        )
        for i in range(n)
    ]


def test_models_microsecond_and_closed_candles() -> None:
    assert to_ms(1_700_000_000_000) == 1_700_000_000_000
    assert to_ms(1_700_000_000_000_000) == 1_700_000_000_000
    parsed = parse_candles([[1_700_000_000_000_000, "1", "2", "0.5", "1.5", "10", "0", "15"]])
    assert len(parsed) == 1
    assert parsed[0].open_time_ms == 1_700_000_000_000
    assert len(closed_candles(_sample_candles(5))) == 4


def test_indicators_and_risk() -> None:
    candles = _sample_candles(30)
    assert sma([c.close for c in candles], 5) is not None
    assert atr(candles, 14) is not None
    assert donchian_upper(candles, 10) is not None
    assert rolling_change_pct([c.close for c in candles], 24) > 0
    assert rvol50([100.0] * 50 + [300.0], basis="hour", window=50) == 3.0

    entry = plan_entry("BTCUSDT", 100.0, equity_usd=10_000.0)
    assert entry is not None and len(entry.tranches) == 3
    pos = plan_position("BTCUSDT", 100.0, 95.0, equity_usd=10_000.0)
    assert pos is not None and pos.notional_usd > 0


def test_cache_and_paper_broker_guardrails(tmp_path: Path) -> None:
    cache_dir = tmp_path / "market" / "klines" / "1d"
    cache_dir.mkdir(parents=True)
    candles = _sample_candles(10)
    write_cache(cache_dir / "BTCUSDT.csv", candles)
    assert len(load_cache(cache_dir / "BTCUSDT.csv")) == 10
    loaded, source = load_symbol_candles(
        "BTCUSDT", "1d", limit=5, allow_network=False, market_data_dir=tmp_path / "market"
    )
    assert source == "cache" and len(loaded) == 5

    guardrails = RiskGuardrails(
        RiskConfig(
            max_positions=2,
            max_position_pct=10.0,
            max_daily_loss_pct=5.0,
            stop_file_path=tmp_path / "trading" / "STOP",
        )
    )
    broker = PaperBroker(tmp_path / "trading" / "paper.db", initial_equity_usd=10_000.0, guardrails=guardrails)

    # Reject above max_position_pct (10% of 10k = 1000)
    over = broker.submit_order(OrderIntent(symbol="BTCUSDT", side="buy", notional_usd=1500.0, price=100.0, stop_price=95.0))
    assert not over.accepted

    ok = broker.submit_order(OrderIntent(symbol="BTCUSDT", side="buy", notional_usd=900.0, price=100.0, stop_price=95.0))
    assert ok.accepted and ok.position is not None

    # Stop loss trigger via mark_to_market
    closed = broker.mark_to_market({"BTCUSDT": 94.0}, trigger_stops=True)
    assert len(closed) == 1
    assert closed[0].close_reason == "stop_loss"

    # STOP kill switch blocks orders
    guardrails.set_stopped(True)
    blocked = broker.submit_order(OrderIntent(symbol="ETHUSDT", side="buy", notional_usd=500.0, price=200.0, stop_price=190.0))
    assert not blocked.accepted
