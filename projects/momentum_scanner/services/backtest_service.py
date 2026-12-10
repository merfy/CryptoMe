"""M8 回测：历史快照 + 之后的 K 线 → 量化「被否决的币后来涨了还是跌了」。

回答的是文档第 11 节 M8 那个问题：每一条一票否决到底有没有价值？做法是把快照里
每个候选币的后续收益算出来，按「等级」和「命中的否决项」分组对比。

本模块全是纯函数，取数通过可注入的 ``fetch_forward`` 完成，所以能离线单测。
真正的网络取数在 ``backtest.py``。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import fmean, median
from typing import Callable, Sequence

from projects.momentum_scanner.clients.binance import Candle
from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services.market_service import (
    DIST_BUY_DIVERGENCE,
    DIST_FAKE_BREAKOUT,
    DIST_UPPER_SHADOW,
    DIST_VOLUME_STALL,
)
from projects.momentum_scanner.services.scan_service import Candidate, ScanResult

HOUR_MS = 3_600_000
HORIZONS_HOURS = (1, 4, 24, 72)

MISSING_TIER = "未入选"

# ---------- 交易成本（docs 34） ----------
# 下面所有收益原本都是「毛收益」：从成交价到结算价，中间没算手续费和滑点。
# 一个来回要付两次单边成本，所以整段持有期按一次 round trip 扣。
# 扣法是直接在百分点上减（−0.30pp），不是乘——收益本身就是百分数，
# 在这个量级上和精确算法差不到 0.01pp。
ROUND_TRIP_COST_PCT = 2 * (settings.TAKER_FEE_PCT + settings.SLIPPAGE_PCT)


def net_return_pct(gross_pct: float, cost_pct: float = ROUND_TRIP_COST_PCT) -> float:
    """毛收益 → 净收益。"""
    return gross_pct - cost_pct


# 派发结构的四个信号，顺序和 market_service.distribution_signals() 保持一致。
DISTRIBUTION_SIGNALS = (
    DIST_UPPER_SHADOW,
    DIST_VOLUME_STALL,
    DIST_FAKE_BREAKOUT,
    DIST_BUY_DIVERGENCE,
)


def parse_utc_ms(text: str) -> int:
    parsed = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def drop_tokenized(
    candidates: Sequence[Candidate],
) -> tuple[list[Candidate], list[str]]:
    """剔掉语料里混进来的代币化股票 / ETF，返回 (保留的候选, 被剔掉的交易对)。

    2026-10-07 之前扫出来的快照里混着它们（249 个样本里有 19 个，其中一个还是 4/5
    观察候选）。扫描侧从那以后不再把它们放进池子，但旧快照不会自动变干净：继续拿
    它们当样本，等于用一个**已经不存在的选币口径**去验证现在的规则。

    判据和扫描侧共用 ``settings.is_tokenized_asset``，只用快照自己记的字段，不联网。
    """
    kept: list[Candidate] = []
    dropped: list[str] = []
    for candidate in candidates:
        if settings.is_tokenized_asset(candidate.name, candidate.coingecko_id or ""):
            dropped.append(candidate.symbol)
        else:
            kept.append(candidate)
    return kept, dropped


@dataclass(frozen=True)
class ForwardOutcome:
    """一个候选币在某个持有周期上的结果。"""

    symbol: str
    tier: str | None
    score_text: str
    veto_codes: tuple[str, ...]
    entry_price: float
    hours: int
    matured: bool
    return_pct: float | None
    distribution_signals: tuple[str, ...] = ()
    # VETO_LEVERAGE 的两个连续输入。存下来才能做阈值扫描——光靠二元命中分组
    # 是等不到样本的（实测触发率 ~1%，见 docs 19.7）。
    oi_change_24h_pct: float | None = None
    funding_8h_pct: float | None = None
    # 扫描时刻的 24h 涨幅。标签报告拿它当**对照**：如果单看这个数字就把样本分得
    # 一样开，那 Jev 的标签就没有额外信息（docs 36）。
    change_24h_pct: float | None = None
    # 扫描时刻的流通市值。分层统计要用它把「标签只是市值的代理」这个可能拆开
    # （docs 37）：档内比较才谈得上「同样大小的币里，标签高的那半更好吗」。
    market_cap_usd: float | None = None


@dataclass(frozen=True)
class Bucket:
    label: str
    count: int  # 有收益的样本数
    pending: int  # 周期还没走完
    missing: int  # 周期走完了但拿不到对应 K 线
    avg_return_pct: float | None
    median_return_pct: float | None
    win_rate: float | None
    best_pct: float | None
    worst_pct: float | None


def return_pct_at(
    entry_price: float | None,
    candles: Sequence[Candle],
    entry_ms: int,
    hours: int,
) -> float | None:
    """入场后第 hours 小时那根 K 线的收盘收益。

    要求 ``candles`` 是按时间升序、从 entry_ms 开始的 1h K 线；按 open_time
    精确匹配，缺根就是 None（不拿相邻 K 线凑）。
    """
    if not entry_price or entry_price <= 0 or hours <= 0:
        return None
    target = entry_ms + (hours - 1) * HOUR_MS
    for candle in candles:
        if candle.open_time_ms == target:
            return (candle.close / entry_price - 1.0) * 100.0
    return None


def evaluate(
    result: ScanResult,
    fetch_forward: Callable[[str, int], Sequence[Candle]],
    hours: int,
    now_ms: int | None = None,
) -> list[ForwardOutcome]:
    """算出 ``result`` 里每个候选币在 hours 小时后的收益。

    ``fetch_forward(symbol, entry_ms)`` 由调用方实现，返回 entry_ms 之后的 1h K 线。
    快照缺 ``end_utc`` 就抛错——老快照没有入场时刻，无法回测。
    """
    if not result.end_utc:
        raise ValueError("快照缺少 end_utc（数据截止时刻），无法定位入场时点")
    entry_ms = parse_utc_ms(result.end_utc)
    matured = now_ms is None or entry_ms + hours * HOUR_MS <= now_ms

    outcomes: list[ForwardOutcome] = []
    for candidate in result.candidates:
        candles: Sequence[Candle] = fetch_forward(candidate.symbol, entry_ms) if matured else []
        outcomes.append(
            ForwardOutcome(
                symbol=candidate.symbol,
                tier=candidate.tier,
                score_text=candidate.score_text,
                veto_codes=tuple(candidate.veto_codes),
                entry_price=candidate.price,
                hours=hours,
                matured=matured,
                return_pct=return_pct_at(candidate.price, candles, entry_ms, hours),
                distribution_signals=tuple(candidate.distribution_signals),
                oi_change_24h_pct=candidate.oi_change_24h_pct,
                funding_8h_pct=candidate.funding_8h_pct,
                change_24h_pct=candidate.change_24h_pct,
                market_cap_usd=candidate.market_cap_usd,
            )
        )
    return outcomes


def bucket_of(
    label: str, outcomes: Sequence[ForwardOutcome], cost_pct: float = 0.0
) -> Bucket:
    returns = [
        net_return_pct(o.return_pct, cost_pct)
        for o in outcomes
        if o.return_pct is not None
    ]
    pending = sum(1 for o in outcomes if not o.matured)
    missing = sum(1 for o in outcomes if o.matured and o.return_pct is None)
    if not returns:
        return Bucket(label, 0, pending, missing, None, None, None, None, None)
    return Bucket(
        label=label,
        count=len(returns),
        pending=pending,
        missing=missing,
        avg_return_pct=fmean(returns),
        median_return_pct=median(returns),
        win_rate=sum(1 for r in returns if r > 0) / len(returns),
        best_pct=max(returns),
        worst_pct=min(returns),
    )


def overall(outcomes: Sequence[ForwardOutcome], cost_pct: float = 0.0) -> Bucket:
    return bucket_of("全部候选", outcomes, cost_pct)


def by_tier(outcomes: Sequence[ForwardOutcome], cost_pct: float = 0.0) -> list[Bucket]:
    order = (settings.TIER_STRONG, settings.TIER_WATCH, MISSING_TIER)
    groups: dict[str, list[ForwardOutcome]] = {key: [] for key in order}
    for outcome in outcomes:
        groups.setdefault(outcome.tier or MISSING_TIER, []).append(outcome)
    return [bucket_of(key, groups[key], cost_pct) for key in groups if groups[key]]


def by_veto(
    outcomes: Sequence[ForwardOutcome],
    cost_pct: float = 0.0,
) -> list[tuple[str, Bucket, Bucket]]:
    """每条否决项：命中组的收益 vs 没命中组的收益。

    命中组明显更差，说明这条规则在赚钱；两组差不多，说明它只是在减少样本。
    """
    codes = sorted({code for outcome in outcomes for code in outcome.veto_codes})
    result = []
    for code in codes:
        hit = [o for o in outcomes if code in o.veto_codes]
        clean = [o for o in outcomes if code not in o.veto_codes]
        result.append(
            (
                code,
                bucket_of(f"{code} 命中", hit, cost_pct),
                bucket_of("未命中", clean, cost_pct),
            )
        )
    return result


def signal_histogram(outcomes: Sequence[ForwardOutcome]) -> dict[int, int]:
    """命中 0/1/2/3/4 项派发信号各有多少个候选。"""
    histogram: dict[int, int] = {}
    for outcome in outcomes:
        count = len(outcome.distribution_signals)
        histogram[count] = histogram.get(count, 0) + 1
    return dict(sorted(histogram.items()))


def sweep_distribution_threshold(
    outcomes: Sequence[ForwardOutcome],
    thresholds: Sequence[int] = (1, 2, 3, 4),
    cost_pct: float = 0.0,
) -> list[tuple[int, Bucket, Bucket]]:
    """把「命中 >= N 项派发信号即否决」的 N 从 1 扫到 4，看哪一档分得最开。

    阈值低 → 命中组大、但里面混着没事的币；阈值高 → 命中组小、样本不够。
    这个扫描是用**已经存好的信号**离线重算的，不重新取 K 线，所以可以随便试。
    """
    result = []
    for threshold in thresholds:
        hit = [o for o in outcomes if len(o.distribution_signals) >= threshold]
        clean = [o for o in outcomes if len(o.distribution_signals) < threshold]
        result.append(
            (
                threshold,
                bucket_of(f"命中 >= {threshold} 项", hit, cost_pct),
                bucket_of("未命中", clean, cost_pct),
            )
        )
    return result


# VETO_LEVERAGE 的阈值敏感性扫描用的档位。当前生效值是 50 / 0.10（见 settings.py）。
LEVERAGE_OI_THRESHOLDS = (20.0, 50.0, 100.0, 200.0)
LEVERAGE_FUNDING_THRESHOLDS = (0.02, 0.05, 0.10, 0.20)


def _sweep_metric(
    outcomes: Sequence[ForwardOutcome],
    value_of: Callable[[ForwardOutcome], float | None],
    thresholds: Sequence[float],
    cost_pct: float = 0.0,
) -> list[tuple[float, Bucket, Bucket]]:
    """单变量阈值扫描：``value_of(o) >= 阈值`` 的样本 vs 其余样本。

    只统计**有该字段、且周期已经走完**的样本。未到期或无数据的样本混进来，会让
    每一档的分母各不相同，看着像口径不一致，其实是在比不同的东西。
    """
    usable = [o for o in outcomes if o.return_pct is not None and value_of(o) is not None]
    rows: list[tuple[float, Bucket, Bucket]] = []
    for threshold in thresholds:
        hit = [o for o in usable if value_of(o) >= threshold]
        clean = [o for o in usable if value_of(o) < threshold]
        rows.append(
            (
                threshold,
                bucket_of(f">= {threshold:g}", hit, cost_pct),
                bucket_of(f"< {threshold:g}", clean, cost_pct),
            )
        )
    return rows


def sweep_leverage_oi(
    outcomes: Sequence[ForwardOutcome],
    thresholds: Sequence[float] = LEVERAGE_OI_THRESHOLDS,
    cost_pct: float = 0.0,
) -> list[tuple[float, Bucket, Bucket]]:
    """只看「24h OI 增长」这一半：OI 高（不管费率）的币后来是不是更差。"""
    return _sweep_metric(outcomes, lambda o: o.oi_change_24h_pct, thresholds, cost_pct)


def sweep_leverage_funding(
    outcomes: Sequence[ForwardOutcome],
    thresholds: Sequence[float] = LEVERAGE_FUNDING_THRESHOLDS,
    cost_pct: float = 0.0,
) -> list[tuple[float, Bucket, Bucket]]:
    """只看「8h 资金费率」这一半：费率越极端（多头越挤）后来是不是越差。"""
    return _sweep_metric(outcomes, lambda o: o.funding_8h_pct, thresholds, cost_pct)


def by_signal(
    outcomes: Sequence[ForwardOutcome],
    signals: Sequence[str] = DISTRIBUTION_SIGNALS,
    cost_pct: float = 0.0,
) -> list[tuple[str, Bucket, Bucket]]:
    """单个派发信号各自的区分度：命中它的 vs 没命中它的。"""
    result = []
    for signal in signals:
        hit = [o for o in outcomes if signal in o.distribution_signals]
        clean = [o for o in outcomes if signal not in o.distribution_signals]
        result.append(
            (
                signal,
                bucket_of(f"{signal} 命中", hit, cost_pct),
                bucket_of("未命中", clean, cost_pct),
            )
        )
    return result


# ---------- 入场时点（docs 23） ----------
# 「什么时候进」和「进了之后拿多久」是两个问题。evaluate() 回答后者（T0 市价建仓），
# 这里回答前者：结算价固定成窗口最后一根 K 线的收盘，只换入场价。
ENTRY_WINDOW_HOURS = 24
ENTRY_DELAY_HOURS = (1, 4)
ENTRY_PULLBACK_PCTS = (3.0, 5.0, 8.0)
# 分批建仓的档位，等权。None 表示市价那一份，数字表示挂对应百分比的回踩限价。
ENTRY_LADDER = (None, 3.0, 5.0)

# 报告里的入场方式，顺序就是打印顺序。key 由 entry_values() 解释。
ENTRY_METHODS: tuple[tuple[str, str], ...] = (
    ("T0 立刻市价", "market"),
    *((f"等 {hours} 根 1h 收盘", f"delay{hours}") for hours in ENTRY_DELAY_HOURS),
    *((f"挂 -{pct:g}% 限价", f"pb{pct:g}") for pct in ENTRY_PULLBACK_PCTS),
    ("1/3 市价 + 1/3 挂 -3% + 1/3 挂 -5%", "ladder"),
)


@dataclass(frozen=True)
class EntryProfile:
    """一个候选在信号之后 ``ENTRY_WINDOW_HOURS`` 小时内的入场画像。

    挂单没成交的档位记 ``None`` 而不是 0——汇总时要靠它算成交率，也要靠它把
    「没成交的那批后来涨了多少」单独拎出来看。
    """

    symbol: str
    tier: str | None
    market_pct: float
    delay_pct: dict[int, float]
    pullback_pct: dict[float, float | None]
    mfe_pct: float
    mae_pct: float
    ladder_pct: float


@dataclass(frozen=True)
class EntryRow:
    """一种入场方式在一个分组上的汇总。``count`` 是成交数，``total`` 是分组样本数。"""

    label: str
    count: int
    total: int
    avg_pct: float | None
    median_pct: float | None
    win_rate: float | None


def entry_profile(
    symbol: str,
    tier: str | None,
    entry_price: float | None,
    candles: Sequence[Candle],
    entry_ms: int,
    window: int = ENTRY_WINDOW_HOURS,
) -> EntryProfile | None:
    """算出一只候选的入场画像；K 线不齐或缺价就返回 ``None``。

    和 ``return_pct_at`` 一样按 ``open_time`` 精确匹配，缺根不拿相邻 K 线凑。
    结算价统一取窗口最后一根 K 线的收盘，所以各档之间只有入场价不同。
    """
    if not entry_price or entry_price <= 0 or window <= 0:
        return None
    by_time = {candle.open_time_ms: candle for candle in candles}
    found = [by_time.get(entry_ms + i * HOUR_MS) for i in range(window)]
    if any(candle is None for candle in found):
        return None
    window_candles = [candle for candle in found if candle is not None]

    close_ref = window_candles[-1].close
    market_pct = (close_ref / entry_price - 1) * 100
    delays = {
        hours: (close_ref / window_candles[hours - 1].close - 1) * 100
        for hours in ENTRY_DELAY_HOURS
        if hours <= window
    }
    pullbacks: dict[float, float | None] = {}
    for pct in ENTRY_PULLBACK_PCTS:
        limit = entry_price * (1 - pct / 100)
        pullbacks[pct] = (
            (close_ref / limit - 1) * 100
            if any(candle.low <= limit for candle in window_candles)
            else None
        )

    tranches = []
    for pct in ENTRY_LADDER:
        if pct is None:
            tranches.append(market_pct)
        else:
            value = pullbacks.get(pct)
            tranches.append(value if value is not None else 0.0)  # 没成交＝钱闲着

    return EntryProfile(
        symbol=symbol,
        tier=tier,
        market_pct=market_pct,
        delay_pct=delays,
        pullback_pct=pullbacks,
        mfe_pct=(max(candle.high for candle in window_candles) / entry_price - 1) * 100,
        mae_pct=(min(candle.low for candle in window_candles) / entry_price - 1) * 100,
        ladder_pct=fmean(tranches) if tranches else 0.0,
    )


def entry_values(profile: EntryProfile, key: str) -> float | None:
    """取某个入场方式的结果；挂单没成交返回 ``None``，key 不认识就抛 ``KeyError``。

    key 只认 ``ENTRY_METHODS`` 里那几个，而且是用同一组常量拼出来的——
    两边各写一份字符串的话，改阈值时很容易只改一处。
    """
    if key == "market":
        return profile.market_pct
    if key == "ladder":
        return profile.ladder_pct
    for hours in ENTRY_DELAY_HOURS:
        if key == f"delay{hours}":
            return profile.delay_pct.get(hours)
    for pct in ENTRY_PULLBACK_PCTS:
        if key == f"pb{pct:g}":
            return profile.pullback_pct.get(pct)
    raise KeyError(f"未知的入场方式：{key}")


def summarise_entry(
    profiles: Sequence[EntryProfile],
    key: str,
    label: str = "",
    cost_pct: float = 0.0,
) -> EntryRow:
    """一种入场方式的平均 / 中位 / 胜率，以及成交率用的两个计数。"""
    values = [
        net_return_pct(value, cost_pct)
        for value in (entry_values(p, key) for p in profiles)
        if value is not None
    ]
    if not values:
        return EntryRow(label or key, 0, len(profiles), None, None, None)
    return EntryRow(
        label=label or key,
        count=len(values),
        total=len(profiles),
        avg_pct=fmean(values),
        median_pct=median(values),
        win_rate=sum(1 for value in values if value > 0) / len(values),
    )


def group_by_tier(
    profiles: Sequence[EntryProfile],
) -> list[tuple[str, list[EntryProfile]]]:
    """按等级分组，顺序和 by_tier() 保持一致。"""
    order = (settings.TIER_STRONG, settings.TIER_WATCH, MISSING_TIER)
    groups: dict[str, list[EntryProfile]] = {key: [] for key in order}
    for profile in profiles:
        groups.setdefault(profile.tier or MISSING_TIER, []).append(profile)
    return [(key, groups[key]) for key in order if groups[key]]
