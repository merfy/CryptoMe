from __future__ import annotations

from pathlib import Path

from crypto_core.models import DAY_MS
from projects.funding_carry.client import FundingRecord, load_funding_cache, write_funding_cache
from projects.funding_carry.service import compute_opportunities, run_backtest
from projects.funding_carry.validation import run_validation


def test_funding_cache_opportunities_and_validation_offline(tmp_path: Path) -> None:
    start_ms = 1_577_836_800_000  # 2020-01-01T00:00:00Z
    recs_high = [
        FundingRecord(start_ms + i * (8 * 3_600_000), 0.0004, 50_000.0)
        for i in range(600)
    ]
    recs_low = [
        FundingRecord(start_ms + i * (8 * 3_600_000), 0.00001, 3_000.0)
        for i in range(600)
    ]
    write_funding_cache(tmp_path / "BTCUSDT.csv", recs_high)
    write_funding_cache(tmp_path / "ETHUSDT.csv", recs_low)

    loaded = load_funding_cache(tmp_path / "BTCUSDT.csv")
    assert len(loaded) == 600

    opps = compute_opportunities(
        funding_dir=tmp_path,
        symbols=("BTCUSDT", "ETHUSDT"),
        allow_live_premium=False,
    )
    by_sym = {row["symbol"]: row for row in opps["opportunities"]}
    assert by_sym["BTCUSDT"]["signal"] == "建仓"
    assert by_sym["BTCUSDT"]["crowding"] == "多头极度拥挤"
    assert by_sym["ETHUSDT"]["signal"] == "平仓/观望"

    bt = run_backtest(funding_dir=tmp_path, symbols=("BTCUSDT", "ETHUSDT"), start_date="2020-01-01")
    assert bt["metrics"]["total_return_pct"] > 0
    assert bt["trades_count"] >= 1

    rep = run_validation(
        funding_dir=tmp_path,
        save=True,
        report_path=tmp_path / "validation.json",
    )
    assert len(rep["gates"]) == 5
    assert (tmp_path / "validation.json").is_file()
