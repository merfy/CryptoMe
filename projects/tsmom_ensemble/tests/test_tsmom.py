from __future__ import annotations

import math
from pathlib import Path

from crypto_core.market_data import write_cache
from crypto_core.models import DAY_MS, Candle
from projects.tsmom_ensemble.service import compute_current_signals, run_backtest
from projects.tsmom_ensemble.validation import run_validation


def _trend_candles(n: int = 260, drift: float = 0.004, vol_usd: float = 2_000_000.0) -> list[Candle]:
    start_ms = 1_577_836_800_000  # 2020-01-01
    price = 100.0
    out: list[Candle] = []
    for i in range(n):
        nxt = price * math.exp(drift + (0.01 if i % 2 == 0 else -0.008))
        out.append(
            Candle(
                open_time_ms=start_ms + i * DAY_MS,
                open=price,
                high=max(price, nxt) * 1.01,
                low=min(price, nxt) * 0.99,
                close=nxt,
                volume=1000.0,
                quote_volume=vol_usd,
            )
        )
        price = nxt
    return out


def test_tsmom_signals_backtest_and_validation_offline(tmp_path: Path) -> None:
    kdir = tmp_path / "klines" / "1d"
    kdir.mkdir(parents=True)
    write_cache(kdir / "BTCUSDT.csv", _trend_candles(320, drift=0.005, vol_usd=10_000_000.0))
    write_cache(kdir / "ETHUSDT.csv", _trend_candles(320, drift=0.004, vol_usd=8_000_000.0))
    write_cache(kdir / "SOLUSDT.csv", _trend_candles(320, drift=-0.004, vol_usd=6_000_000.0))

    sigs = compute_current_signals(market_data_dir=tmp_path)
    assert sigs["universe_size"] == 3
    by_sym = {row["symbol"]: row for row in sigs["positions"]}
    assert by_sym["BTCUSDT"]["score"] > by_sym["SOLUSDT"]["score"]
    assert by_sym["SOLUSDT"]["target_weight_pct"] == 0.0

    bt = run_backtest(market_data_dir=tmp_path, start_date="2020-01-01")
    assert len(bt["equity_curve"]) > 100
    assert bt["metrics"]["total_return_pct"] > 0

    rep = run_validation(
        market_data_dir=tmp_path,
        trials=10,
        save=True,
        report_path=tmp_path / "validation.json",
    )
    assert len(rep["gates"]) == 5
    assert (tmp_path / "validation.json").is_file()
