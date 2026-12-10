from __future__ import annotations

import math
from pathlib import Path

from crypto_core.market_data import write_cache
from crypto_core.models import DAY_MS, Candle
from projects.xs_momentum.service import compute_rankings, run_backtest
from projects.xs_momentum.validation import run_validation


def _synth_series(n: int = 240, drift: float = 0.003, vol_usd: float = 5_000_000.0) -> list[Candle]:
    start_ms = 1_577_836_800_000  # 2020-01-01
    price = 100.0
    out: list[Candle] = []
    for i in range(n):
        nxt = price * math.exp(drift + (0.008 if i % 2 == 0 else -0.006))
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


def test_xs_momentum_rankings_backtest_and_validation(tmp_path: Path) -> None:
    kdir = tmp_path / "klines" / "1d"
    kdir.mkdir(parents=True)
    write_cache(kdir / "BTCUSDT.csv", _synth_series(260, drift=0.002, vol_usd=20_000_000.0))
    write_cache(kdir / "SOLUSDT.csv", _synth_series(260, drift=0.007, vol_usd=15_000_000.0))
    write_cache(kdir / "ADAUSDT.csv", _synth_series(260, drift=-0.003, vol_usd=10_000_000.0))

    rk = compute_rankings(market_data_dir=tmp_path)
    assert rk["btc_throttle_pct"] == 100.0
    by_sym = {row["symbol"]: row for row in rk["rankings"]}
    assert by_sym["SOLUSDT"]["selected"] is True
    assert by_sym["ADAUSDT"]["selected"] is False

    bt = run_backtest(market_data_dir=tmp_path, start_date="2020-01-01")
    assert bt["metrics"]["total_return_pct"] > 0

    rep = run_validation(
        market_data_dir=tmp_path,
        trials=10,
        save=True,
        report_path=tmp_path / "validation.json",
    )
    assert len(rep["gates"]) == 5
    assert (tmp_path / "validation.json").is_file()
