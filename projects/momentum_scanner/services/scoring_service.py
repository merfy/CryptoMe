"""「Ross Crypto 6 条」里的 5 个可量化条件打分。

第 3 条（催化剂）是定性判断，走 AI 催化分析模块，不参与这里的分级。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from projects.momentum_scanner.config import settings


@dataclass(frozen=True)
class ConditionResult:
    key: str
    label: str
    raw_value: float | None
    threshold_text: str
    passed: bool


def _passes_change(value: float | None) -> bool:
    return value is not None and value >= settings.MIN_CHANGE_24H_PCT


def _passes_rvol(value: float | None) -> bool:
    return value is not None and value >= settings.MIN_RVOL50


def _passes_market_cap(value: float | None) -> bool:
    return (
        value is not None
        and settings.MIN_MARKET_CAP_USD <= value <= settings.MAX_MARKET_CAP_USD
    )


def _passes_volume(value: float | None) -> bool:
    return value is not None and value >= settings.MIN_QUOTE_VOLUME_24H_USD


def _passes_rel_strength(value: float | None) -> bool:
    return value is not None and value >= settings.MIN_REL_STRENGTH_PP


CHECKS = {
    "change_24h_pct": _passes_change,
    "rvol50": _passes_rvol,
    "market_cap_usd": _passes_market_cap,
    "quote_volume_24h_usd": _passes_volume,
    "rel_strength_pp": _passes_rel_strength,
}


def evaluate(values: Mapping[str, float | None]) -> list[ConditionResult]:
    """按 CONDITIONS 的顺序逐条判定，顺序要和界面上的明细表一致。"""
    results: list[ConditionResult] = []
    for condition in settings.CONDITIONS:
        check = CHECKS[condition.key]
        raw = values.get(condition.key)
        results.append(
            ConditionResult(
                key=condition.key,
                label=condition.label,
                raw_value=raw,
                threshold_text=condition.threshold_text,
                passed=check(raw),
            )
        )
    return results


def score(results: list[ConditionResult]) -> int:
    return sum(1 for result in results if result.passed)


def classify(total: int) -> str | None:
    if total >= settings.TIER_STRONG_SCORE:
        return settings.TIER_STRONG
    if total == settings.TIER_WATCH_SCORE:
        return settings.TIER_WATCH
    return None


def summarize(results: list[ConditionResult]) -> str:
    return f"{score(results)}/{len(results)}"
