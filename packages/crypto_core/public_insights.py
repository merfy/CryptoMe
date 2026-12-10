"""Public signal track record and watchlist portfolio correlation/drawdown checkup."""

from __future__ import annotations

import json
import math
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from crypto_core.market_data import load_symbol_candles
from crypto_core.models import DAY_MS, SNAPSHOT_NAME_RE
from crypto_core.paths import MARKET_DATA_DIR, SCANNER_DATA_DIR
from crypto_core.portfolio import compute_equity_metrics


def _date_from_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")


def _parse_iso_ms(text: str | None) -> int | None:
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def _summarize_returns(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {
            "count": 0,
            "win_rate_pct": None,
            "avg_return_pct": None,
            "median_return_pct": None,
        }
    wins = sum(1 for v in values if v > 0)
    return {
        "count": len(values),
        "win_rate_pct": round(wins / len(values) * 100.0, 1),
        "avg_return_pct": round(statistics.fmean(values), 2),
        "median_return_pct": round(statistics.median(values), 2),
    }


def compute_signal_track_record(
    *,
    scanner_data_dir: Path | None = None,
    market_data_dir: Path | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    """Evaluate historical scanner candidate forward +1d/+3d/+7d returns using local 1d candles."""
    s_dir = Path(scanner_data_dir) if scanner_data_dir else SCANNER_DATA_DIR
    m_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
    hist_dir = s_dir / "history"

    if not hist_dir.is_dir():
        return {
            "total_signals": 0,
            "snapshots_scanned": 0,
            "horizons": {
                "1d": _summarize_returns([]),
                "3d": _summarize_returns([]),
                "7d": _summarize_returns([]),
            },
            "by_tier": {},
            "recent": [],
        }

    files = sorted(
        (p for p in hist_dir.glob("*.json") if SNAPSHOT_NAME_RE.match(p.stem)),
        reverse=True,
    )

    candle_cache: dict[str, dict[str, float]] = {}

    def _close_map(symbol: str) -> dict[str, float]:
        if symbol not in candle_cache:
            candles, _ = load_symbol_candles(
                symbol, interval="1d", limit=1000, allow_network=False, market_data_dir=m_dir
            )
            candle_cache[symbol] = {_date_from_ms(c.open_time_ms): c.close for c in candles}
        return candle_cache[symbol]

    seen_day_sym: set[tuple[str, str]] = set()
    rows: list[dict[str, Any]] = []
    snapshots_scanned = 0

    for snap_path in files[:180]:
        try:
            raw = json.loads(snap_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if raw.get("no_data"):
            continue
        snapshots_scanned += 1
        ts_str = raw.get("end_utc") or raw.get("scan_started_utc")
        snap_ms = _parse_iso_ms(ts_str)
        if snap_ms is None:
            continue
        snap_date = _date_from_ms(snap_ms)

        for cand in raw.get("candidates") or []:
            sym = str(cand.get("symbol") or "").upper()
            tier = cand.get("tier")
            entry_price = cand.get("price")
            if not sym or not tier or not entry_price or float(entry_price) <= 0:
                continue
            if (snap_date, sym) in seen_day_sym:
                continue

            # Skip candidates with blocking vetos
            vetos = cand.get("veto") or []
            if any(v.get("status") == "triggered" for v in vetos):
                continue

            seen_day_sym.add((snap_date, sym))
            c_map = _close_map(sym)
            ep = float(entry_price)

            def _fwd(days_ahead: int) -> float | None:
                target_date = _date_from_ms(snap_ms + days_ahead * DAY_MS)
                px = c_map.get(target_date)
                if px is None or px <= 0:
                    return None
                return round((px / ep - 1.0) * 100.0, 2)

            rows.append(
                {
                    "stamp": snap_path.stem,
                    "date": snap_date,
                    "symbol": sym,
                    "tier": str(tier),
                    "score_text": cand.get("score_text") or f"{cand.get('score', 0)}/5",
                    "entry_price": ep,
                    "ret_1d_pct": _fwd(1),
                    "ret_3d_pct": _fwd(3),
                    "ret_7d_pct": _fwd(7),
                }
            )

    r1 = [r["ret_1d_pct"] for r in rows if r["ret_1d_pct"] is not None]
    r3 = [r["ret_3d_pct"] for r in rows if r["ret_3d_pct"] is not None]
    r7 = [r["ret_7d_pct"] for r in rows if r["ret_7d_pct"] is not None]

    by_tier: dict[str, dict[str, Any]] = {}
    for tier_name in ("强势候选", "观察候选"):
        t_rows = [r for r in rows if r["tier"] == tier_name]
        by_tier[tier_name] = {
            "total": len(t_rows),
            "1d": _summarize_returns([r["ret_1d_pct"] for r in t_rows if r["ret_1d_pct"] is not None]),
            "3d": _summarize_returns([r["ret_3d_pct"] for r in t_rows if r["ret_3d_pct"] is not None]),
            "7d": _summarize_returns([r["ret_7d_pct"] for r in t_rows if r["ret_7d_pct"] is not None]),
        }

    return {
        "total_signals": len(rows),
        "snapshots_scanned": snapshots_scanned,
        "horizons": {
            "1d": _summarize_returns(r1),
            "3d": _summarize_returns(r3),
            "7d": _summarize_returns(r7),
        },
        "by_tier": by_tier,
        "recent": rows[:limit],
    }


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float:
    n = len(xs)
    if n < 2:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den_x = math.sqrt(sum((x - mx) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - my) ** 2 for y in ys))
    if den_x <= 1e-12 or den_y <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, num / (den_x * den_y)))


def compute_portfolio_checkup(
    symbols: Sequence[str],
    *,
    days: int = 90,
    market_data_dir: Path | None = None,
) -> dict[str, Any]:
    """Compute pairwise Pearson correlation matrix and equal-weight drawdown vs BTC."""
    m_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
    clean_syms: list[str] = []
    seen: set[str] = set()
    for raw in symbols:
        sym = raw.strip().upper()
        if not sym:
            continue
        if not sym.endswith(("USDT", "USDC", "FDUSD", "BTC", "ETH")):
            sym = f"{sym}USDT"
        if sym not in seen:
            seen.add(sym)
            clean_syms.append(sym)
        if len(clean_syms) >= 15:
            break

    returns_by_sym: dict[str, dict[int, float]] = {}
    missing_symbols: list[str] = []
    valid_symbols: list[str] = []

    for sym in clean_syms:
        candles, _ = load_symbol_candles(
            sym, interval="1d", limit=max(days + 15, 120), allow_network=False, market_data_dir=m_dir
        )
        if len(candles) < 20:
            missing_symbols.append(sym)
            continue
        rets: dict[int, float] = {}
        for i in range(1, len(candles)):
            prev_c = candles[i - 1].close
            if prev_c > 0:
                rets[candles[i].open_time_ms] = candles[i].close / prev_c - 1.0
        returns_by_sym[sym] = rets
        valid_symbols.append(sym)

    if len(valid_symbols) < 2:
        return {
            "available": False,
            "reason": "至少需要 2 个具备本地日线数据的币种才能进行相关性体检",
            "symbols": valid_symbols,
            "missing_symbols": missing_symbols,
            "days_evaluated": 0,
            "avg_correlation": None,
            "risk_label": "样本不足",
            "risk_tone": "neutral",
            "matrix": [],
            "portfolio_metrics": None,
            "btc_metrics": None,
            "curve": [],
        }

    common_ts = sorted(set.intersection(*(set(returns_by_sym[s].keys()) for s in valid_symbols)))
    common_ts = common_ts[-days:]
    if len(common_ts) < 15:
        return {
            "available": False,
            "reason": f"重叠有效交易日不足（仅 {len(common_ts)} 天，至少需要 15 天）",
            "symbols": valid_symbols,
            "missing_symbols": missing_symbols,
            "days_evaluated": len(common_ts),
            "avg_correlation": None,
            "risk_label": "样本不足",
            "risk_tone": "neutral",
            "matrix": [],
            "portfolio_metrics": None,
            "btc_metrics": None,
            "curve": [],
        }

    series_map = {s: [returns_by_sym[s][t] for t in common_ts] for s in valid_symbols}
    n = len(valid_symbols)
    matrix: list[list[float]] = []
    off_diag: list[float] = []
    for i in range(n):
        row: list[float] = []
        for j in range(n):
            if i == j:
                row.append(1.0)
            else:
                c = round(_pearson(series_map[valid_symbols[i]], series_map[valid_symbols[j]]), 3)
                row.append(c)
                if j > i:
                    off_diag.append(c)
        matrix.append(row)

    avg_corr = round(statistics.fmean(off_diag), 3) if off_diag else 0.0
    if avg_corr >= 0.78:
        risk_label, risk_tone = "高同涨同跌风险", "neg"
    elif avg_corr >= 0.55:
        risk_label, risk_tone = "中等分散", "warn"
    else:
        risk_label, risk_tone = "分散度良好", "pos"

    # Equal-weight portfolio & BTC benchmark normalized curve (base = 100)
    btc_candles, _ = load_symbol_candles(
        "BTCUSDT", interval="1d", limit=max(days + 15, 120), allow_network=False, market_data_dir=m_dir
    )
    btc_rets: dict[int, float] = {}
    for i in range(1, len(btc_candles)):
        if btc_candles[i - 1].close > 0:
            btc_rets[btc_candles[i].open_time_ms] = btc_candles[i].close / btc_candles[i - 1].close - 1.0

    port_eq = 100.0
    btc_eq = 100.0
    port_curve_pts: list[tuple[int, float]] = [(common_ts[0] - DAY_MS, 100.0)]
    btc_curve_pts: list[tuple[int, float]] = [(common_ts[0] - DAY_MS, 100.0)]
    curve: list[dict[str, Any]] = []

    for idx, ts in enumerate(common_ts):
        r_p = sum(series_map[s][idx] for s in valid_symbols) / float(n)
        r_b = btc_rets.get(ts, 0.0)
        port_eq *= 1.0 + r_p
        btc_eq *= 1.0 + r_b
        port_curve_pts.append((ts, port_eq))
        btc_curve_pts.append((ts, btc_eq))
        curve.append(
            {
                "time": ts // 1000,
                "portfolio": round(port_eq, 2),
                "btc": round(btc_eq, 2),
            }
        )

    port_metrics = compute_equity_metrics(port_curve_pts).to_dict()
    btc_metrics = compute_equity_metrics(btc_curve_pts).to_dict()

    return {
        "available": True,
        "reason": None,
        "symbols": valid_symbols,
        "missing_symbols": missing_symbols,
        "days_evaluated": len(common_ts),
        "avg_correlation": avg_corr,
        "risk_label": risk_label,
        "risk_tone": risk_tone,
        "matrix": matrix,
        "portfolio_metrics": port_metrics,
        "btc_metrics": btc_metrics,
        "curve": curve,
    }
