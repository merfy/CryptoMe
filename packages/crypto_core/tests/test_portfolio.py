from __future__ import annotations

from pathlib import Path

from crypto_core.indicators import ema_series
from crypto_core.market_data import write_cache
from crypto_core.models import DAY_MS, Candle
from crypto_core.portfolio import (
    align_trading_days,
    compute_equity_metrics,
    is_excluded_symbol,
    load_daily_panel,
    point_in_time_universe,
    split_chronological_folds,
)


def _synth_candles(n: int = 80, base_price: float = 100.0, base_vol: float = 1_000_000.0) -> list[Candle]:
    start_ms = 1_700_000_000_000 - (1_700_000_000_000 % DAY_MS)
    return [
        Candle(
            open_time_ms=start_ms + i * DAY_MS,
            open=base_price + i * 0.5,
            high=base_price + i * 0.5 + 1.0,
            low=base_price + i * 0.5 - 1.0,
            close=base_price + i * 0.5 + 0.2,
            volume=1000.0,
            quote_volume=base_vol,
        )
        for i in range(n)
    ]


def test_ema_series() -> None:
    vals = [1.0] * 10
    emas = ema_series(vals, 5)
    assert emas[:4] == [None, None, None, None]
    assert emas[4] == 1.0
    assert emas[-1] == 1.0


def test_portfolio_universe_alignment_and_metrics(tmp_path: Path) -> None:
    kdir = tmp_path / "klines" / "1d"
    kdir.mkdir(parents=True)
    write_cache(kdir / "BTCUSDT.csv", _synth_candles(90, 100.0, 5_000_000.0))
    write_cache(kdir / "ETHUSDT.csv", _synth_candles(90, 50.0, 3_000_000.0))
    write_cache(kdir / "USDCUSDT.csv", _synth_candles(90, 1.0, 9_000_000.0))

    assert is_excluded_symbol("USDCUSDT")
    panel = load_daily_panel(market_data_dir=tmp_path, min_bars=60, now_ms=1_900_000_000_000)
    assert set(panel) == {"BTCUSDT", "ETHUSDT"}

    days, by_sym = align_trading_days(panel, min_active_symbols=2)
    assert len(days) == 90
    top = point_in_time_universe(by_sym, days[-1], top_n=1, vol_window=30, min_history=60)
    assert top == ["BTCUSDT"]

    curve = [(days[i], 10_000.0 * (1.0 + 0.002 * i)) for i in range(60)]
    metrics = compute_equity_metrics(curve)
    assert metrics.total_return_pct > 0
    assert metrics.sharpe > 0
    folds = split_chronological_folds(curve, n_folds=5)
    assert len(folds) == 5
