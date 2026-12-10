"""扫描快照落盘。

界面上写着「仅手动扫描请求行情，浏览使用保存的快照」——所以每轮扫描都要
留一份 JSON，既能给页面兜底，也是后续回测的数据基础。
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from projects.momentum_scanner.services.scoring_service import ConditionResult
from projects.momentum_scanner.services.scan_service import Candidate, ScanResult
from projects.momentum_scanner.services.veto_service import VetoHit

from crypto_core.paths import SCANNER_DATA_DIR

DEFAULT_DATA_DIR = SCANNER_DATA_DIR

# 快照文件名是 UTC 紧凑写法（`2026-10-08T041624Z.json`），不是标准 ISO8601。
# 落盘和读回都用这一个正则：它同时承担「哪些文件是快照」的判定，见 list_history。
SNAPSHOT_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2})(\d{2})(\d{2})Z$")


def _jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {k: _jsonable(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def candidate_to_dict(candidate: Candidate) -> dict[str, Any]:
    data = _jsonable(candidate)
    if is_dataclass(candidate):
        data["score_text"] = candidate.score_text
        data["veto_codes"] = candidate.veto_codes
        data["unknown_veto_codes"] = candidate.unknown_veto_codes
    return data


def result_to_dict(result: ScanResult) -> dict[str, Any]:
    payload = _jsonable(result)
    payload["candidates"] = [candidate_to_dict(c) for c in result.candidates]
    payload["counts"] = {
        "scanned": result.scanned_symbols,
        "full_computed": result.full_computed,
        "prescreened_skipped": result.prescreened_skipped,
        "strong": result.strong_count,
        "watch": result.watch_count,
        "data_issue": result.data_issue_count,
        "excluded_tokenized": len(result.excluded_tokenized),
    }
    return payload


def write_snapshot(
    result: ScanResult, data_dir: Path | None = None, *, write_latest: bool = True
) -> Path | None:
    """落盘一轮扫描。

    ``write_latest=False`` 用于历史回归（``--end-time``）：那种结果是给对照用的，
    不应该覆盖看板读取的 ``latest_scan.json``。
    """
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    base.mkdir(parents=True, exist_ok=True)
    payload = result_to_dict(result)

    latest: Path | None = None
    if write_latest:
        latest = base / "latest_scan.json"
        latest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    history_dir = base / "history"
    history_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    (history_dir / f"{stamp}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    try:
        from projects.momentum_scanner.store import history_index

        history_index.update_history_index(base, stamp, result)
    except Exception:
        pass
    return latest


# --------------------------------------------------------------------------
# 读回
# --------------------------------------------------------------------------


def candidate_from_dict(payload: dict[str, Any]) -> Candidate:
    candidate = Candidate(
        symbol=payload["symbol"],
        asset=payload.get("asset", payload["symbol"]),
        name=payload.get("name") or payload.get("asset", payload["symbol"]),
        coingecko_id=payload.get("coingecko_id"),
        price=float(payload.get("price") or 0.0),
        change_24h_pct=payload.get("change_24h_pct"),
        rvol50=payload.get("rvol50"),
        market_cap_usd=payload.get("market_cap_usd"),
        quote_volume_24h_usd=payload.get("quote_volume_24h_usd"),
        btc_change_24h_pct=payload.get("btc_change_24h_pct"),
        rel_strength_pp=payload.get("rel_strength_pp"),
        score=int(payload.get("score") or 0),
        tier=payload.get("tier"),
        data_quality=payload.get("data_quality") or "正常",
        distribution_signals=list(payload.get("distribution_signals") or []),
        # 合约字段（VETO_LEVERAGE 的输入）。漏掉这三个，快照在磁盘上有值、读回来
        # 全是 None——回测就会拿着一个缺了杠杆数据的子集算统计，而且看不出少了什么。
        oi_change_24h_pct=payload.get("oi_change_24h_pct"),
        funding_8h_pct=payload.get("funding_8h_pct"),
        oi_notional_usd=payload.get("oi_notional_usd"),
    )
    candidate.conditions = [
        ConditionResult(
            key=row.get("key", ""),
            label=row.get("label", ""),
            raw_value=row.get("raw_value"),
            threshold_text=row.get("threshold_text", ""),
            passed=bool(row.get("passed")),
        )
        for row in payload.get("conditions", [])
    ]
    candidate.veto = [
        VetoHit(
            code=row.get("code", ""),
            status=row.get("status", ""),
            detail=row.get("detail", ""),
        )
        for row in payload.get("veto", [])
    ]
    return candidate


def result_from_dict(payload: dict[str, Any]) -> ScanResult:
    result = ScanResult(
        scanned_symbols=int(payload.get("scanned_symbols") or 0),
        prescreened_skipped=int(payload.get("prescreened_skipped") or 0),
        full_computed=int(payload.get("full_computed") or 0),
        end_utc=payload.get("end_utc"),
        scan_started_utc=payload.get("scan_started_utc") or "",
        rvol_basis=payload.get("rvol_basis") or "day",
        # 2026-10-11 之前的快照没有这个字段，读回 None（界面显示占位符，不编数字）。
        duration_seconds=payload.get("duration_seconds"),
        btc_change_24h_pct=payload.get("btc_change_24h_pct"),
        excluded_tokenized=list(payload.get("excluded_tokenized") or []),
        errors=dict(payload.get("errors") or {}),
    )
    result.candidates = [candidate_from_dict(row) for row in payload.get("candidates", [])]
    return result


def read_snapshot(path: Path) -> ScanResult:
    return result_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def list_history(data_dir: Path | None = None) -> list[Path]:
    """历史快照路径，按时间倒序（最新的在前）。

    只认文件名符合快照写法的那些。`history/` 里还住着采集脚本自己的状态文件
    （`.harvest_state.json`），`pathlib.glob` 连点开头的也一起匹配——不过滤的话
    它会当一行假快照出现在历史表里，选中就读出一份空结果。
    """
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    history = base / "history"
    if not history.is_dir():
        return []
    return sorted(
        (path for path in history.glob("*.json") if SNAPSHOT_NAME_RE.match(path.stem)),
        reverse=True,
    )


def latest_snapshot(data_dir: Path | None = None) -> Path | None:
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    latest = base / "latest_scan.json"
    return latest if latest.is_file() else None
