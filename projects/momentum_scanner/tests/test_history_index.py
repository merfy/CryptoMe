"""Unit tests for momentum scanner lightweight history index and diff engine."""

from __future__ import annotations

import json
from pathlib import Path

from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services.scan_service import Candidate, ScanResult
from projects.momentum_scanner.services.scoring_service import ConditionResult
from projects.momentum_scanner.services.veto_service import STATUS_TRIGGERED, VetoHit
from projects.momentum_scanner.store import history_index, snapshot


def _make_cand(
    symbol: str,
    *,
    price: float = 10.0,
    tier: str = settings.TIER_STRONG,
    score: int = 5,
    change_24h_pct: float = 18.0,
    vetoed: bool = False,
) -> Candidate:
    c = Candidate(
        symbol=symbol,
        asset=symbol.replace("USDT", ""),
        name=symbol.replace("USDT", ""),
        coingecko_id=None,
        price=price,
        change_24h_pct=change_24h_pct,
        rvol50=2.5,
        market_cap_usd=500_000_000.0,
        quote_volume_24h_usd=50_000_000.0,
        btc_change_24h_pct=1.0,
        rel_strength_pp=12.0,
        score=score,
        tier=tier,
    )
    c.conditions = [
        ConditionResult(key=f"c{i}", label=f"c{i}", raw_value=1.0, threshold_text=">=0", passed=i < score)
        for i in range(5)
    ]
    if vetoed:
        c.veto = [VetoHit(settings.VETO_LIQUIDITY, STATUS_TRIGGERED, "spread too wide")]
    return c


def _write_stamp(data_dir: Path, stamp: str, end_utc: str, candidates: list[Candidate]) -> ScanResult:
    res = ScanResult(
        scanned_symbols=100,
        prescreened_skipped=80,
        full_computed=len(candidates),
        end_utc=end_utc,
        scan_started_utc=end_utc,
        rvol_basis="day",
        candidates=candidates,
    )
    hdir = data_dir / "history"
    hdir.mkdir(parents=True, exist_ok=True)
    (hdir / f"{stamp}.json").write_text(
        json.dumps(snapshot.result_to_dict(res), ensure_ascii=False),
        encoding="utf-8",
    )
    return res


def test_sync_and_annotate_history_diffs(tmp_path: Path) -> None:
    _write_stamp(
        tmp_path,
        "2026-12-09T100000Z",
        "2026-12-09T10:00:00Z",
        [
            _make_cand("SOLUSDT", price=100.0, tier=settings.TIER_WATCH, score=4),
            _make_cand("DOGEUSDT", price=0.20, tier=settings.TIER_WATCH, score=4, change_24h_pct=11.0),
        ],
    )
    # Identical run 15m later
    _write_stamp(
        tmp_path,
        "2026-12-09T101500Z",
        "2026-12-09T10:15:00Z",
        [
            _make_cand("SOLUSDT", price=101.0, tier=settings.TIER_WATCH, score=4),
            _make_cand("DOGEUSDT", price=0.20, tier=settings.TIER_WATCH, score=4, change_24h_pct=11.0),
        ],
    )
    # 30m later: SOL upgraded to Strong, DOGE removed, SUI added
    r3 = _write_stamp(
        tmp_path,
        "2026-12-09T103000Z",
        "2026-12-09T10:30:00Z",
        [
            _make_cand("SOLUSDT", price=105.0, tier=settings.TIER_STRONG, score=5),
            _make_cand("SUIUSDT", price=3.0, tier=settings.TIER_STRONG, score=5),
        ],
    )

    entries = history_index.load_or_sync_history_index(tmp_path)
    assert len(entries) == 3
    assert (tmp_path / "history" / "index.json").is_file()
    # list_history must still ignore index.json
    assert len(snapshot.list_history(tmp_path)) == 3

    annotated = history_index.annotate_history_diffs(entries)
    assert annotated[0]["stamp"] == "2026-12-09T103000Z"
    assert annotated[0]["has_change"] is True
    assert annotated[0]["added_symbols"] == ["SUIUSDT"]
    assert annotated[0]["removed_symbols"] == ["DOGEUSDT"]
    assert annotated[0]["upgraded_symbols"] == ["SOLUSDT"]

    assert annotated[1]["stamp"] == "2026-12-09T101500Z"
    assert annotated[1]["has_change"] is False

    # Build diff for latest run (r3)
    run_diff, deltas, removed = history_index.build_scan_diff(entries, "2026-12-09T103000Z", r3)
    assert run_diff["has_change"] is True
    assert run_diff["unchanged_streak_runs"] == 0
    assert run_diff["upgraded"] == ["SOLUSDT"]
    assert run_diff["added"] == ["SUIUSDT"]
    assert run_diff["removed"] == ["DOGEUSDT"]

    sol = deltas["SOLUSDT"]
    assert sol["streak_runs"] == 3
    assert sol["first_seen_price"] == 100.0
    assert sol["since_entry_pct"] == 5.0
    assert sol["tier_change"] == "upgraded"
    assert sol["prev_score_text"] == "4/5"
    assert sol["is_new_run"] is False

    sui = deltas["SUIUSDT"]
    assert sui["streak_runs"] == 1
    assert sui["is_new_run"] is True
    assert sui["is_new_1h"] is True

    assert len(removed) == 1
    assert removed[0]["symbol"] == "DOGEUSDT"
    assert removed[0]["reason_code"] == "momentum_faded"


def test_unchanged_streak_calculation(tmp_path: Path) -> None:
    _write_stamp(
        tmp_path,
        "2026-12-09T090000Z",
        "2026-12-09T09:00:00Z",
        [_make_cand("BTCUSDT", price=50000.0)],
    )
    _write_stamp(
        tmp_path,
        "2026-12-09T091500Z",
        "2026-12-09T09:15:00Z",
        [_make_cand("BTCUSDT", price=50200.0)],
    )
    r3 = _write_stamp(
        tmp_path,
        "2026-12-09T093000Z",
        "2026-12-09T09:30:00Z",
        [_make_cand("BTCUSDT", price=50500.0)],
    )
    entries = history_index.load_or_sync_history_index(tmp_path)
    run_diff, deltas, removed = history_index.build_scan_diff(entries, "2026-12-09T093000Z", r3)
    assert run_diff["has_change"] is False
    assert run_diff["unchanged_streak_runs"] == 3
    assert run_diff["unchanged_since_utc"] == "2026-12-09T09:00:00Z"
    assert deltas["BTCUSDT"]["streak_runs"] == 3
    assert deltas["BTCUSDT"]["since_entry_pct"] == 1.0
    assert removed == []
