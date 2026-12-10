"""检验 TypeSafe 标签到底有没有区分度（docs 36）。纯函数。

只做一件事：把「标签值」和「实际后续收益」放在一起看，标签高的那半是不是真的
比低的那半好。**必须**用我们自己的语料算——标签本身只是 Jev 的主观判断，
问它「接下来会涨吗」实测只有 0.49，问涨跌等于抛硬币（docs 36）。

两个刻意的设计：

* 阈值固定成**全样本中位数**，不按每次重抽重算。否则置信区间说的是「另一个
  切分方式下的差」，不是「这个切分的差有多少抽样噪声」。
* 置信区间按**快照做块重抽**，不是按样本独立重抽。同一个快照里的十几个候选
  共享同一段大盘行情，独立重抽会把它们当互不相干的信息，区间假窄——这正是
  这个语料最容易自欺的地方（几百个样本其实只来自几十个时点，还严重偏在两天）。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from statistics import fmean
from typing import Mapping, Sequence

from projects.momentum_scanner.services.backtest_service import ForwardOutcome, net_return_pct
from projects.momentum_scanner.services.label_service import market_cap_band

# 一个标签要至少这么多**独立时点**才值得看。低于这个数，区间基本覆盖 0，
# 报告里会直接写「样本太散」。
MIN_SNAPSHOTS_FOR_VERDICT = 8

MIN_SIDE_COUNT = 8

# 一个市值档至少要有这么多条，才值得在档内切两半（两半各 MIN_SIDE_COUNT）。
MIN_BAND_ROWS = 2 * MIN_SIDE_COUNT

# 没有市值的样本单独一档：不能塞进任何一个档，也不能丢掉。
UNKNOWN_BAND = "市值未知"

# 对照组：不算 Jev 的标签，只按扫描时刻的 24h 涨幅切两半。Jev 的标签必须在
# **这一条之上**还有区分度才值得看——否则花掉的那些 token 只是把「涨得多」
# 换了个说法。它跟着标签一起进 ``rows.labels``，所以能走同一套切分和重抽。
BASELINE_FIELD = "raw_change_24h_pct"


@dataclass(frozen=True)
class LabeledReturn:
    """一个候选：标签 + 它的实际后续收益（已扣成本）。"""

    snapshot: str
    symbol: str
    tier: str | None
    labels: dict[str, float]
    net_return_pct: float
    market_cap_usd: float | None = None


@dataclass(frozen=True)
class Side:
    count: int
    avg_return_pct: float | None
    win_rate: float | None


@dataclass(frozen=True)
class LabelSummary:
    field: str
    kind: str
    threshold: float | None
    low: Side
    high: Side
    diff_pp: float | None  # 高半 − 低半（百分点）
    ci_low: float | None
    ci_high: float | None
    rho: float | None  # 秩相关：标签值与收益
    snapshots: int
    note: str = ""

    @property
    def decisive(self) -> bool:
        """区间不过 0 且两半样本都够——只有这种才值得往界面上放。"""
        if self.ci_low is None or self.ci_high is None:
            return False
        return (self.ci_low > 0 and self.ci_high > 0) or (
            self.ci_low < 0 and self.ci_high < 0
        )


def build_rows(
    outcomes: Sequence[ForwardOutcome],
    records: Mapping[str, Mapping[str, float]],
    snapshot_name: str,
    cost_pct: float,
) -> list[LabeledReturn]:
    """把一轮快照的回测结果和标签按交易对接起来。缺标签 / 缺收益的都不进统计。"""
    rows: list[LabeledReturn] = []
    for outcome in outcomes:
        labels = records.get(outcome.symbol)
        if not labels or outcome.return_pct is None:
            continue
        rows.append(
            LabeledReturn(
                snapshot=snapshot_name,
                symbol=outcome.symbol,
                tier=outcome.tier,
                labels={
                    **dict(labels),
                    **(
                        {BASELINE_FIELD: outcome.change_24h_pct}
                        if outcome.change_24h_pct is not None
                        else {}
                    ),
                },
                net_return_pct=net_return_pct(outcome.return_pct, cost_pct),
                market_cap_usd=outcome.market_cap_usd,
            )
        )
    return rows


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def median_threshold(rows: Sequence[LabeledReturn], field: str) -> float | None:
    values = sorted(row.labels[field] for row in rows if field in row.labels)
    if len(values) < 2 * MIN_SIDE_COUNT:
        return None
    return _median(values)


def split(
    rows: Sequence[LabeledReturn], field: str, threshold: float | None
) -> tuple[list[LabeledReturn], list[LabeledReturn]]:
    if threshold is None:
        return [], []
    low = [row for row in rows if field in row.labels and row.labels[field] < threshold]
    high = [row for row in rows if field in row.labels and row.labels[field] >= threshold]
    return low, high


def _side(rows: Sequence[LabeledReturn]) -> Side:
    returns = [row.net_return_pct for row in rows]
    if not returns:
        return Side(0, None, None)
    return Side(
        count=len(returns),
        avg_return_pct=fmean(returns),
        win_rate=sum(1 for value in returns if value > 0) / len(returns),
    )


def _ranks(values: Sequence[float]) -> list[float]:
    """平均秩（并列取平均）。没有 scipy，自己算。"""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    index = 0
    while index < len(order):
        end = index
        while end + 1 < len(order) and values[order[end + 1]] == values[order[index]]:
            end += 1
        average = (index + end) / 2 + 1
        for position in range(index, end + 1):
            ranks[order[position]] = average
        index = end + 1
    return ranks


def spearman(rows: Sequence[LabeledReturn], field: str) -> float | None:
    """标签值与收益的秩相关。样本太少或某一侧没有变化时返回 ``None``。"""
    pairs = [(row.labels[field], row.net_return_pct) for row in rows if field in row.labels]
    return _rank_correlation(pairs)


def _rank_correlation(pairs: Sequence[tuple[float, float]]) -> float | None:
    """两列的秩相关（并列取平均秩）。没有 scipy，自己算。"""
    if len(pairs) < 2 * MIN_SIDE_COUNT:
        return None
    label_ranks = _ranks([pair[0] for pair in pairs])
    return_ranks = _ranks([pair[1] for pair in pairs])
    n = len(pairs)
    mean = (n + 1) / 2
    covariance = sum(
        (label_ranks[i] - mean) * (return_ranks[i] - mean) for i in range(n)
    )
    variance_label = sum((rank - mean) ** 2 for rank in label_ranks) ** 0.5
    variance_return = sum((rank - mean) ** 2 for rank in return_ranks) ** 0.5
    if not variance_label or not variance_return:
        return None
    return covariance / (variance_label * variance_return)


def difference_ci(
    rows: Sequence[LabeledReturn],
    field: str,
    threshold: float,
    *,
    iterations: int = 2000,
    seed: int = 0,
) -> tuple[float, float, float]:
    """高半减低半的均值差，以及按快照块重抽的 95% 区间。"""
    if iterations <= 0:
        low, high = split(rows, field, threshold)
        if len(low) < MIN_SIDE_COUNT or len(high) < MIN_SIDE_COUNT:
            return (0.0, 0.0, 0.0)
        point = fmean(row.net_return_pct for row in high) - fmean(
            row.net_return_pct for row in low
        )
        return (point, point, point)

    def diff(items: Sequence[LabeledReturn]) -> float | None:
        low, high = split(items, field, threshold)
        if len(low) < MIN_SIDE_COUNT or len(high) < MIN_SIDE_COUNT:
            return None
        return fmean(row.net_return_pct for row in high) - fmean(
            row.net_return_pct for row in low
        )

    point = diff(rows)
    if point is None:
        return (0.0, 0.0, 0.0)

    by_snapshot: dict[str, list[LabeledReturn]] = {}
    for row in rows:
        by_snapshot.setdefault(row.snapshot, []).append(row)
    names = sorted(by_snapshot)
    rng = random.Random(seed)
    draws: list[float] = []
    for _ in range(iterations):
        resampled: list[LabeledReturn] = []
        for _ in range(len(names)):
            resampled.extend(by_snapshot[names[rng.randrange(len(names))]])
        value = diff(resampled)
        if value is not None:
            draws.append(value)
    if len(draws) < iterations // 2:
        return (point, point, point)  # 重抽大多凑不出两半：区间没有意义，收成一个点
    draws.sort()
    return (point, draws[int(0.025 * len(draws))], draws[int(0.975 * len(draws)) - 1])


def summarise(
    rows: Sequence[LabeledReturn],
    field: str,
    kind: str,
    *,
    iterations: int = 2000,
    seed: int = 0,
) -> LabelSummary:
    threshold = median_threshold(rows, field)
    low, high = split(rows, field, threshold)
    snapshots = len({row.snapshot for row in rows if field in row.labels})
    note = ""
    if threshold is None:
        note = f"样本不足（要两半各 {MIN_SIDE_COUNT} 个）"
        return LabelSummary(field, kind, None, Side(0, None, None), Side(0, None, None),
                            None, None, None, None, snapshots, note)
    # 标签几乎只有一个取值时（比如四个 shape 概率里有一个在整批语料里恒为 0），
    # 中位数会把所有样本分到同一半。这时「差 = 0」不是「没有效果」，是**测不了**——
    # 必须和「测了、区间含 0」区分开，否则最像噪声的那个标签反而显得最无害。
    if len(low) < MIN_SIDE_COUNT or len(high) < MIN_SIDE_COUNT:
        note = f"切不出两半（低半 {len(low)} · 高半 {len(high)}），这个标签在这批语料里几乎是常数"
        return LabelSummary(field, kind, threshold, _side(low), _side(high),
                            None, None, None, spearman(rows, field), snapshots, note)
    point, ci_low, ci_high = difference_ci(rows, field, threshold,
                                           iterations=iterations, seed=seed)
    if snapshots < MIN_SNAPSHOTS_FOR_VERDICT:
        note = f"只有 {snapshots} 个时点，区间不可信"
    return LabelSummary(
        field=field,
        kind=kind,
        threshold=threshold,
        low=_side(low),
        high=_side(high),
        diff_pp=point,
        ci_low=ci_low,
        ci_high=ci_high,
        rho=spearman(rows, field),
        snapshots=snapshots,
        note=note,
    )


# ---------------------------------------------------------------------------
# 控制市值：档内比较（docs 37）
# ---------------------------------------------------------------------------
# 上面那张表有个陷阱：三个「显著」标签实测都和市值共线——`p_hype` 的高半中位市值
# 只有 $33M、低半 $573M，各市值档**内部**的标签中位数基本就是市值排序（docs 36.6）。
# 而项目里本来就有一条已知结论：微盘拉高更差。所以「标签高的一半更差」很可能只是
# 「微盘更差」换了个说法。
#
# 拆法：在每个市值档**内部**按该档自己的标签中位数切两半，再按样本数加权汇总。
# 这样比的是「同样大小的币里，标签高的那半是不是更差」，市值被消掉了。代价是每档
# 只剩几十条，区间会变宽——**这正是应该付的代价**，不能因为区间变宽就说标签没用。


@dataclass(frozen=True)
class BandSplit:
    """一个市值档内的两半。``threshold`` 是**该档自己**的标签中位数。"""

    band: str
    count: int
    threshold: float | None
    low: Side
    high: Side
    diff_pp: float | None


@dataclass(frozen=True)
class StratifiedSummary:
    field: str
    bands: tuple[BandSplit, ...]
    included: int  # 参与汇总的样本数
    pooled_diff_pp: float | None  # 档内差的样本数加权平均
    ci_low: float | None
    ci_high: float | None
    cap_rho: float | None  # 标签与 ln(市值) 的秩相关：共线有多强
    note: str = ""

    @property
    def decisive(self) -> bool:
        """区间不过 0 —— 控制市值之后还剩区分度，这种才值得往界面上放。"""
        if self.ci_low is None or self.ci_high is None:
            return False
        return (self.ci_low > 0 and self.ci_high > 0) or (
            self.ci_low < 0 and self.ci_high < 0
        )


def band_of(row: LabeledReturn) -> str:
    return market_cap_band(row.market_cap_usd) or UNKNOWN_BAND


def _by_band(rows: Sequence[LabeledReturn]) -> dict[str, list[LabeledReturn]]:
    groups: dict[str, list[LabeledReturn]] = {}
    for row in rows:
        groups.setdefault(band_of(row), []).append(row)
    return groups


def band_thresholds(
    rows: Sequence[LabeledReturn], field: str
) -> dict[str, float]:
    """每个档**自己**的标签中位数。档内样本太少的不给阈值（不参与汇总）。"""
    thresholds: dict[str, float] = {}
    for band, items in _by_band(rows).items():
        values = [row.labels[field] for row in items if field in row.labels]
        if len(values) >= MIN_BAND_ROWS:
            thresholds[band] = _median(values)
    return thresholds


def _band_diff(
    items: Sequence[LabeledReturn], field: str, threshold: float | None
) -> float | None:
    if threshold is None:
        return None
    low, high = split(items, field, threshold)
    if len(low) < MIN_SIDE_COUNT or len(high) < MIN_SIDE_COUNT:
        return None
    return fmean(row.net_return_pct for row in high) - fmean(
        row.net_return_pct for row in low
    )


def band_splits(
    rows: Sequence[LabeledReturn], field: str, thresholds: Mapping[str, float]
) -> list[BandSplit]:
    """每个档一条：两半的均值 / 胜率，以及档内差。顺序按市值从小到大。"""
    order = {"micro_cap": 0, "small_cap": 1, "mid_cap": 2, "large_cap": 3, UNKNOWN_BAND: 4}
    out: list[BandSplit] = []
    for band, items in sorted(_by_band(rows).items(), key=lambda kv: order.get(kv[0], 9)):
        threshold = thresholds.get(band)
        low, high = split(items, field, threshold)
        out.append(
            BandSplit(
                band=band,
                count=len(items),
                threshold=threshold,
                low=_side(low),
                high=_side(high),
                diff_pp=_band_diff(items, field, threshold),
            )
        )
    return out


def _pooled_diff(
    rows: Sequence[LabeledReturn], field: str, thresholds: Mapping[str, float]
) -> tuple[float | None, int]:
    """档内差的**样本数加权**平均。返回 ``(差, 参与汇总的样本数)``。

    加权而不是简单平均：某个档只剩十几条时，它的差本身噪声很大，不该和 100 多条的
    档说话一样大声。
    """
    numerator = 0.0
    weight = 0
    for band, items in _by_band(rows).items():
        diff = _band_diff(items, field, thresholds.get(band))
        if diff is None:
            continue
        low, high = split(items, field, thresholds[band])
        numerator += diff * (len(low) + len(high))
        weight += len(low) + len(high)
    if not weight:
        return None, 0
    return numerator / weight, weight


def _cap_rank_corr(rows: Sequence[LabeledReturn], field: str) -> float | None:
    """标签与 ln(市值) 的秩相关。市值偏得太厉害，取对数才谈得上「排序」。"""
    pairs = [
        (row.labels[field], math.log(row.market_cap_usd))
        for row in rows
        if field in row.labels and row.market_cap_usd and row.market_cap_usd > 0
    ]
    return _rank_correlation(pairs)


def stratified(
    rows: Sequence[LabeledReturn],
    field: str,
    *,
    iterations: int = 2000,
    seed: int = 0,
) -> StratifiedSummary:
    """控制市值的分桶：档内切两半 → 加权汇总 → 按快照块重抽的 95% 区间。"""
    thresholds = band_thresholds(rows, field)
    bands = tuple(band_splits(rows, field, thresholds))
    cap_rho = _cap_rank_corr(rows, field)
    point, included = _pooled_diff(rows, field, thresholds)
    if point is None:
        return StratifiedSummary(
            field,
            bands,
            included,
            None,
            None,
            None,
            cap_rho,
            f"每个市值档都凑不出两半（档内要各 {MIN_SIDE_COUNT} 条），这一列只能看档内单列",
        )
    if iterations <= 0:
        return StratifiedSummary(field, bands, included, point, point, point, cap_rho)

    by_snapshot: dict[str, list[LabeledReturn]] = {}
    for row in rows:
        by_snapshot.setdefault(row.snapshot, []).append(row)
    names = sorted(by_snapshot)
    rng = random.Random(seed)
    draws: list[float] = []
    for _ in range(iterations):
        resampled: list[LabeledReturn] = []
        for _ in range(len(names)):
            resampled.extend(by_snapshot[names[rng.randrange(len(names))]])
        value, _ = _pooled_diff(resampled, field, thresholds)
        if value is not None:
            draws.append(value)
    if len(draws) < iterations // 2:
        return StratifiedSummary(field, bands, included, point, point, point, cap_rho)
    draws.sort()
    return StratifiedSummary(
        field,
        bands,
        included,
        point,
        draws[int(0.025 * len(draws))],
        draws[int(0.975 * len(draws)) - 1],
        cap_rho,
    )
