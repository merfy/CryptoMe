"""信号快照落盘（docs/03 第 5.4 节）。

命名沿用扫描器快照的紧凑 UTC 写法（`2026-10-08T041624Z`，不是标准 ISO8601）与
同一个正则，两份语料的时间戳一眼就能对上。路径是
`data/signals/<SYMBOL>/<YYYY-MM-DDTHHMMSSZ>.json`。

每份快照**必须**带 `params` 与 `rule_version`：半年后回看这份信号时，要能还原出
「当时用的是哪套规则」，否则语料不可复现（docs/01 第 25 节的教训）。
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services.signal_service import Signal

from crypto_core.paths import TA_DATA_DIR

DEFAULT_DATA_DIR = TA_DATA_DIR

# 与 crypto-momentum-scanner/store/snapshot.py 的 SNAPSHOT_NAME_RE 完全一致。
SIGNAL_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2})(\d{2})(\d{2})Z$")


def _jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {key: _jsonable(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def snapshot_name(as_of_ms: int) -> str:
    """快照文件名：UTC 紧凑写法。落盘与读回共用，改名就等于改语料口径。"""
    moment = datetime.fromtimestamp(as_of_ms / 1000, tz=timezone.utc)
    return moment.strftime("%Y-%m-%dT%H%M%SZ")


def signal_to_dict(
    signal: Signal,
    *,
    params: Optional[dict] = None,
    interval: str = settings.SINGLE_INTERVAL,
    rule_version: str = settings.RULE_VERSION,
) -> dict:
    """快照载荷。第 5.4 节点名的字段一个不少，其余判定依据整包带上。"""
    regime = signal.regime
    return {
        "symbol": signal.symbol,
        "as_of_ms": signal.as_of_ms,
        "interval": interval,
        "rule_version": rule_version,
        "regime": {
            "state": regime.state,
            "tradable": regime.tradable,
            "ma_long": regime.ma_long,
            "slope_pct": regime.slope_pct,
            "rs_vs_btc_pp": regime.rs_vs_btc_pp,
        },
        "signal": {
            "triggered": signal.triggered,
            "donchian_upper": signal.donchian_upper,
            "entry_price": signal.entry_price,
            "stop_price": signal.stop_price,
            "stop_distance_pct": signal.stop_distance_pct,
            "atr": signal.atr,
            "veto_codes": list(signal.veto_codes),
        },
        "params": dict(settings.resolve_params(params)),
        "reasons": list(regime.reasons),
        "notes": list(signal.notes),
    }


def write_signal(
    signal: Signal,
    *,
    params: Optional[dict] = None,
    interval: str = settings.SINGLE_INTERVAL,
    data_dir: Optional[Path] = None,
) -> Path:
    """落一份信号快照，返回写出的路径。目录按交易对分。"""
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    payload = signal_to_dict(signal, params=params, interval=interval)
    symbol_dir = base / "signals" / signal.symbol
    symbol_dir.mkdir(parents=True, exist_ok=True)
    path = symbol_dir / f"{snapshot_name(signal.as_of_ms)}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def list_signals(symbol: str, *, data_dir: Optional[Path] = None) -> list[Path]:
    """某个交易对的历史快照，按文件名（即时间）升序。非快照文件跳过。"""
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    symbol_dir = base / "signals" / symbol
    if not symbol_dir.is_dir():
        return []
    return sorted(
        path
        for path in symbol_dir.glob("*.json")
        if SIGNAL_NAME_RE.match(path.stem)
    )
