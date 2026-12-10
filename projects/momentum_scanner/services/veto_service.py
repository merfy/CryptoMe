"""Crypto Momentum 一票否决 V2（8 条）。

设计约定（来自作者和 AI 的对话截图）：只输出 PASS / FAIL 没有用，必须输出
**否决原因代码**，否则以后回测时没法统计「哪一条规则真正帮我少亏了钱」。

同样重要的是三态：triggered / passed / unknown。
「数据不足」不等于「通过」，不能静默放行。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Protocol, Sequence

from projects.momentum_scanner.config import settings

STATUS_TRIGGERED = "triggered"
STATUS_PASSED = "passed"
STATUS_UNKNOWN = "unknown"


@dataclass(frozen=True)
class VetoHit:
    code: str
    status: str
    detail: str


@dataclass
class VetoContext:
    """每一条规则需要的数据都是可选的：缺数据就是 unknown，不是 passed。"""

    # 1 重大解锁
    unlock_7d_pct_of_float: float | None = None
    unlock_30d_pct_of_float: float | None = None
    # 2 成交量可信度
    trusted_volume_share: float | None = None
    low_quality_volume_share: float | None = None
    # 3 盘口 / 滑点
    bid_ask_spread_pct: float | None = None
    planned_slippage_pct: float | None = None
    # 计划仓位在盘口里根本吃不下
    book_too_thin: bool = False
    # 4 派发结构
    distribution_signals: Sequence[str] = field(default_factory=list)
    distribution_data_available: bool = False
    # 5 杠杆
    oi_change_24h_pct: float | None = None
    funding_8h_pct: float | None = None
    # 6 安全事件
    unresolved_security_events: Sequence[str] | None = None
    # 7 传闻
    catalyst_level: str | None = None
    abnormal_structure_count: int = 0
    # 8 数据可验证
    data_quality_ok: bool = True
    missing_fields: Sequence[str] = field(default_factory=list)


class VetoEnricher(Protocol):
    """Optional external veto enrichment hook (e.g. token unlocks, security alerts, catalyst tier)."""

    def enrich(
        self,
        symbol: str,
        asset: str,
        coingecko_id: str | None,
        ctx: VetoContext,
        *,
        end_time_ms: int | None = None,
    ) -> None: ...


def check_unlock(ctx: VetoContext) -> VetoHit:
    if ctx.unlock_7d_pct_of_float is None and ctx.unlock_30d_pct_of_float is None:
        return VetoHit(settings.VETO_UNLOCK, STATUS_UNKNOWN, "缺少解锁日历数据")
    seven = ctx.unlock_7d_pct_of_float or 0.0
    thirty = ctx.unlock_30d_pct_of_float or 0.0
    if seven >= settings.UNLOCK_7D_MAX_PCT_OF_FLOAT:
        return VetoHit(
            settings.VETO_UNLOCK,
            STATUS_TRIGGERED,
            f"未来7天解锁 {seven:.2f}% 流通量（阈值 {settings.UNLOCK_7D_MAX_PCT_OF_FLOAT}%）",
        )
    if thirty >= settings.UNLOCK_30D_MAX_PCT_OF_FLOAT:
        return VetoHit(
            settings.VETO_UNLOCK,
            STATUS_TRIGGERED,
            f"30天累计解锁 {thirty:.2f}% 流通量（阈值 {settings.UNLOCK_30D_MAX_PCT_OF_FLOAT}%）",
        )
    return VetoHit(settings.VETO_UNLOCK, STATUS_PASSED, f"7天 {seven:.2f}% / 30天 {thirty:.2f}%")


def check_volume_quality(ctx: VetoContext) -> VetoHit:
    """两个口径各自独立判定，互不推导。

    源材料给的是「可信成交占比 <35%」**或**「≥50% 来自低质量平台」两条。如果拿
    其中一个去反推另一个，两条就会自相矛盾（可信 40% 反推出低质量 60%，直接命中
    第二条，第一条形同虚设）。所以：给了哪个指标就查哪个指标的阈值，都不给才算未知。
    """
    trusted = ctx.trusted_volume_share
    low_quality = ctx.low_quality_volume_share
    if trusted is None and low_quality is None:
        return VetoHit(settings.VETO_VOLUME_QUALITY, STATUS_UNKNOWN, "缺少多交易所成交量来源")

    if trusted is not None and trusted < settings.MIN_TRUSTED_VOLUME_SHARE:
        return VetoHit(
            settings.VETO_VOLUME_QUALITY,
            STATUS_TRIGGERED,
            f"可信成交占比 {trusted:.1%}（阈值 {settings.MIN_TRUSTED_VOLUME_SHARE:.0%}）",
        )
    if low_quality is not None and low_quality >= settings.MAX_LOW_QUALITY_VOLUME_SHARE:
        return VetoHit(
            settings.VETO_VOLUME_QUALITY,
            STATUS_TRIGGERED,
            f"低质量平台占比 {low_quality:.1%}（阈值 {settings.MAX_LOW_QUALITY_VOLUME_SHARE:.0%}）",
        )
    parts = []
    if trusted is not None:
        parts.append(f"可信成交占比 {trusted:.1%}")
    if low_quality is not None:
        parts.append(f"低质量平台占比 {low_quality:.1%}")
    return VetoHit(
        settings.VETO_VOLUME_QUALITY,
        STATUS_PASSED,
        "，".join(parts),
    )


def check_liquidity(ctx: VetoContext) -> VetoHit:
    if ctx.book_too_thin:
        return VetoHit(
            settings.VETO_LIQUIDITY,
            STATUS_TRIGGERED,
            f"盘口吃不下 {settings.DEPTH_PROBE_NOTIONAL_USD:,.0f} USDT 的计划仓位",
        )
    if ctx.bid_ask_spread_pct is None and ctx.planned_slippage_pct is None:
        return VetoHit(settings.VETO_LIQUIDITY, STATUS_UNKNOWN, "缺少盘口深度数据")
    if (
        ctx.bid_ask_spread_pct is not None
        and ctx.bid_ask_spread_pct > settings.MAX_BID_ASK_SPREAD_PCT
    ):
        return VetoHit(
            settings.VETO_LIQUIDITY,
            STATUS_TRIGGERED,
            f"买卖价差 {ctx.bid_ask_spread_pct:.3%}（阈值 {settings.MAX_BID_ASK_SPREAD_PCT:.1%}）",
        )
    if (
        ctx.planned_slippage_pct is not None
        and ctx.planned_slippage_pct > settings.MAX_PLANNED_SLIPPAGE_PCT
    ):
        return VetoHit(
            settings.VETO_LIQUIDITY,
            STATUS_TRIGGERED,
            f"计划仓位滑点 {ctx.planned_slippage_pct:.3%}"
            f"（阈值 {settings.MAX_PLANNED_SLIPPAGE_PCT:.1%}）",
        )
    return VetoHit(settings.VETO_LIQUIDITY, STATUS_PASSED, "价差与滑点均在阈值内")


def check_distribution(ctx: VetoContext) -> VetoHit:
    if not ctx.distribution_data_available:
        return VetoHit(settings.VETO_DISTRIBUTION, STATUS_UNKNOWN, "缺少足够的历史 K 线")
    hits = list(ctx.distribution_signals)
    if len(hits) >= settings.DISTRIBUTION_MIN_HITS:
        return VetoHit(
            settings.VETO_DISTRIBUTION,
            STATUS_TRIGGERED,
            f"命中 {len(hits)} 项：{'、'.join(hits)}",
        )
    return VetoHit(
        settings.VETO_DISTRIBUTION,
        STATUS_PASSED,
        f"命中 {len(hits)} 项" + (f"：{'、'.join(hits)}" if hits else ""),
    )


def check_leverage(ctx: VetoContext) -> VetoHit:
    if ctx.oi_change_24h_pct is None or ctx.funding_8h_pct is None:
        return VetoHit(settings.VETO_LEVERAGE, STATUS_UNKNOWN, "缺少合约 OI / 资金费率数据")
    if (
        ctx.oi_change_24h_pct >= settings.OI_CHANGE_24H_MIN_PCT
        and ctx.funding_8h_pct >= settings.FUNDING_8H_MIN_PCT
    ):
        return VetoHit(
            settings.VETO_LEVERAGE,
            STATUS_TRIGGERED,
            f"24h OI {ctx.oi_change_24h_pct:+.1f}% 且 8h 资金费率 {ctx.funding_8h_pct:+.3f}%",
        )
    return VetoHit(
        settings.VETO_LEVERAGE,
        STATUS_PASSED,
        f"24h OI {ctx.oi_change_24h_pct:+.1f}%，8h 资金费率 {ctx.funding_8h_pct:+.3f}%",
    )


def check_security(ctx: VetoContext) -> VetoHit:
    if ctx.unresolved_security_events is None:
        return VetoHit(settings.VETO_SECURITY, STATUS_UNKNOWN, "未接入安全事件源")
    events = list(ctx.unresolved_security_events)
    if events:
        return VetoHit(settings.VETO_SECURITY, STATUS_TRIGGERED, "、".join(events))
    return VetoHit(settings.VETO_SECURITY, STATUS_PASSED, "无未解决的安全事件")


def check_rumor_structure(ctx: VetoContext) -> VetoHit:
    """不单独否决：只有「没有可靠催化」且「同时 >= 2 个异常市场结构」才删除。"""
    if ctx.catalyst_level is None:
        return VetoHit(settings.VETO_RUMOR_STRUCTURE, STATUS_UNKNOWN, "催化级别未知")
    reliable = ctx.catalyst_level.upper().startswith(("A", "B"))
    if not reliable and ctx.abnormal_structure_count >= 2:
        return VetoHit(
            settings.VETO_RUMOR_STRUCTURE,
            STATUS_TRIGGERED,
            f"催化级别 {ctx.catalyst_level} 且 {ctx.abnormal_structure_count} 个异常结构",
        )
    return VetoHit(
        settings.VETO_RUMOR_STRUCTURE,
        STATUS_PASSED,
        f"催化级别 {ctx.catalyst_level}，异常结构 {ctx.abnormal_structure_count} 个",
    )


def check_data_quality(ctx: VetoContext) -> VetoHit:
    if not ctx.data_quality_ok:
        missing = "、".join(ctx.missing_fields) or "关键字段"
        return VetoHit(settings.VETO_DATA_QUALITY, STATUS_TRIGGERED, f"缺失：{missing}")
    return VetoHit(settings.VETO_DATA_QUALITY, STATUS_PASSED, "关键数据齐全")


CHECKS = (
    check_unlock,
    check_volume_quality,
    check_liquidity,
    check_distribution,
    check_leverage,
    check_security,
    check_rumor_structure,
    check_data_quality,
)


def run_all(ctx: VetoContext) -> list[VetoHit]:
    return [check(ctx) for check in CHECKS]


def triggered_codes(hits: Iterable[VetoHit]) -> list[str]:
    return [hit.code for hit in hits if hit.status == STATUS_TRIGGERED]


def is_advisory(code: str) -> bool:
    """观察项：命中了也照常展示，但不当成否决结论。"""
    return code in settings.ADVISORY_VETO_CODES


def advisory_codes(hits: Iterable[VetoHit]) -> list[str]:
    return [code for code in triggered_codes(hits) if is_advisory(code)]


def blocking_codes(hits: Iterable[VetoHit]) -> list[str]:
    return [code for code in triggered_codes(hits) if not is_advisory(code)]


def unknown_codes(hits: Iterable[VetoHit]) -> list[str]:
    return [hit.code for hit in hits if hit.status == STATUS_UNKNOWN]


def partition(hits: Sequence[VetoHit]) -> Mapping[str, list[VetoHit]]:
    return {
        STATUS_TRIGGERED: [h for h in hits if h.status == STATUS_TRIGGERED],
        STATUS_PASSED: [h for h in hits if h.status == STATUS_PASSED],
        STATUS_UNKNOWN: [h for h in hits if h.status == STATUS_UNKNOWN],
    }
