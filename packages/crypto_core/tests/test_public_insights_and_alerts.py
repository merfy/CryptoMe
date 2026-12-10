from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from crypto_core.alerts import format_daily_brief_text, send_alert_message
from crypto_core.auth_store import AuthStore
from crypto_core.models import DAY_MS
from crypto_core.public_insights import (
    compute_portfolio_checkup,
    compute_signal_track_record,
)


def _write_1d_csv(market_dir: Path, symbol: str, start_ms: int, closes: list[float]) -> None:
    kdir = market_dir / "klines" / "1d"
    kdir.mkdir(parents=True, exist_ok=True)
    with (kdir / f"{symbol}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["open_time_ms", "open", "high", "low", "close", "volume", "quote_volume"])
        for i, close in enumerate(closes):
            t = start_ms + i * DAY_MS
            writer.writerow([t, close * 0.99, close * 1.01, close * 0.98, close, 100.0, 100.0 * close])


def test_signal_track_record_and_portfolio_checkup(tmp_path: Path) -> None:
    market_dir = tmp_path / "market"
    scanner_dir = tmp_path / "scanner"
    hist_dir = scanner_dir / "history"
    hist_dir.mkdir(parents=True, exist_ok=True)

    # Align snapshot day to candle day 10
    base_ms = 1_700_000_000_000
    snap_ms = base_ms + 10 * DAY_MS
    snap_iso = datetime.fromtimestamp(snap_ms / 1000.0, tz=timezone.utc).isoformat(timespec="seconds")

    # SOL rises +10% after 1d, +20% after 3d, +30% after 7d
    sol_closes = [100.0] * 11 + [110.0, 115.0, 120.0, 122.0, 125.0, 128.0, 130.0] + [130.0 + i * 0.5 for i in range(40)]
    btc_closes = [40_000.0 + i * 120.0 for i in range(len(sol_closes))]
    eth_closes = [2_000.0 + (i % 5) * 20.0 + i * 3.0 for i in range(len(sol_closes))]
    _write_1d_csv(market_dir, "SOLUSDT", base_ms, sol_closes)
    _write_1d_csv(market_dir, "BTCUSDT", base_ms, btc_closes)
    _write_1d_csv(market_dir, "ETHUSDT", base_ms, eth_closes)

    snap_payload = {
        "end_utc": snap_iso,
        "no_data": False,
        "candidates": [
            {"symbol": "SOLUSDT", "tier": "强势候选", "score": 5, "score_text": "5/5", "price": 100.0, "veto": []},
            {"symbol": "ETHUSDT", "tier": "观察候选", "score": 4, "score_text": "4/5", "price": 2000.0, "veto": [{"code": "VETO_LOW_CAP", "status": "triggered"}]},
        ],
    }
    (hist_dir / "2023-11-24T120000Z.json").write_text(json.dumps(snap_payload), encoding="utf-8")

    tr = compute_signal_track_record(scanner_data_dir=scanner_dir, market_data_dir=market_dir, limit=10)
    assert tr["total_signals"] == 1  # ETHUSDT excluded due to triggered veto
    assert tr["horizons"]["1d"]["win_rate_pct"] == 100.0
    assert tr["horizons"]["1d"]["avg_return_pct"] == 10.0
    assert tr["horizons"]["3d"]["avg_return_pct"] == 20.0
    assert tr["horizons"]["7d"]["avg_return_pct"] == 30.0

    chk = compute_portfolio_checkup(["BTCUSDT", "ETHUSDT", "SOLUSDT", "MISSINGUSDT"], days=45, market_data_dir=market_dir)
    assert chk["available"] is True
    assert chk["symbols"] == ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    assert chk["missing_symbols"] == ["MISSINGUSDT"]
    assert len(chk["matrix"]) == 3
    assert chk["matrix"][0][0] == 1.0
    assert chk["matrix"][0][1] == chk["matrix"][1][0]
    assert len(chk["curve"]) == chk["days_evaluated"]

    insufficient = compute_portfolio_checkup(["BTCUSDT"], market_data_dir=market_dir)
    assert insufficient["available"] is False


def test_alert_subscription_and_dispatch(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "users.db")
    local = store.ensure_local_user()
    assert store.get_alert_subscription(local.id)["enabled"] is False

    saved = store.upsert_alert_subscription(
        local.id,
        {
            "enabled": True,
            "channel": "webhook",
            "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/abc",
            "daily_brief": True,
        },
    )
    assert saved["enabled"] is True
    assert saved["channel"] == "webhook"

    text = format_daily_brief_text(
        {
            "regime": {"label": "顺势偏多", "score": 6, "max_score": 10},
            "macro": {"fear_greed": {"value": 62, "label_zh": "贪婪"}, "coinbase_premium": {"btc": {"premium_bps": 8.5}}},
            "core_coins": [
                {"symbol": "BTCUSDT", "price": 50000.0, "change_24h_pct": 2.4},
                {"symbol": "ETHUSDT", "price": 3000.0, "change_24h_pct": 1.5},
            ],
        },
        [{"asset": "SOL", "change_24h_pct": 5.2}],
    )
    assert "顺势偏多" in text and "SOL(+5.20%)" in text

    sent_calls = []

    def mock_post(url: str, payload: dict):
        sent_calls.append((url, payload))
        return (200, '{"ok": true}')

    ok, _ = send_alert_message("webhook", text=text, webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/abc", post_fn=mock_post)
    assert ok is True
    assert sent_calls[-1][1]["msg_type"] == "text"

    ok_tg, _ = send_alert_message("telegram", text=text, telegram_chat_id="12345", telegram_bot_token="tok", post_fn=mock_post)
    assert ok_tg is True
    assert "api.telegram.org/bottok/sendMessage" in sent_calls[-1][0]
