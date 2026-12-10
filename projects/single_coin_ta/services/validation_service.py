"""验证层（docs/03 第 6 节，预注册）：组合回放 + 滚动样本外 + 对照组。

第 6.1 节的关键结论是**验证单元是组合，不是单币**：单币日线上只有 30~60 次突破，
做不了统计推断。所以这里的入口都收一个 `panel = {symbol: daily}`。

滚动切分照抄 CryptoMomentum 的 `scripts/holdout.py`：把时间轴切成 `folds + 2` 个
切点，第 i 折用 `[i, i+1]` 选参、`[i+1, i+2]` 评估，各折的测试期互不重叠。
选参标准是 **train 期望（净 R）最大** —— 「样本内没有最优（train 期望为负）」本身
就是一条要如实报出来的结论，所以哪怕全负也照样选、照样报。

窗口裁剪的写法值得说明：判定某个 bar 是否属于窗口用 `open_time + 1 天 <= end`，
而**喂给回放的是窗口结束之前的全部历史**、只在结果里筛「入场时间在窗口内」的交易。
原因是状态层要 230 根预热，把窗口切冷会让每折前的 10 个月凭空消失 —— 那不是
更严格，那是错的。回放本身是 point-in-time 的，喂更多历史不会带进未来信息。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from statistics import fmean, pstdev
from typing import Optional, Sequence

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services.replay_service import (
    ENTRY_MODE_RANDOM,
    ENTRY_MODE_RULE,
    ReplayResult,
    ReplayStats,
    Trade,
    replay,
    summarize,
)


@dataclass(frozen=True)
class PortfolioResult:
    symbols: tuple[str, ...]
    trades: tuple[Trade, ...]
    stats: ReplayStats
    params: dict
    window: tuple[int, int]
    entry_mode: str


def aggregate(
    trades: Sequence[Trade],
    *,
    starting_equity: float = settings.PLAN_EQUITY_USD,
) -> ReplayStats:
    """把多币的交易流并成一条统计口径。

    期望与盈亏因子走纯 R（与仓位无关）；收益与回撤走一条**按平仓时间交错**的等权
    权益曲线（每笔单冒 0.5% 权益）。同一时间持有多个币时这条曲线会略微高估杠杆，
    所以第 6.4 节的通过线只把它用在第 3 条（净收益为正），主判据是期望与盈亏因子。
    """
    ordered = sorted(trades, key=lambda trade: trade.exit_ms)
    return summarize(ordered, starting_equity=starting_equity)


def window_candles(daily: Sequence[Candle], end_ms: int) -> list[Candle]:
    """窗口结束前的全部已收盘日线（含预热段）。"""
    return [c for c in daily if c.open_time_ms + settings.DAY_MS <= end_ms]


def replay_portfolio(
    panel: dict,
    *,
    params: dict | None = None,
    start_ms: int | None = None,
    end_ms: int | None = None,
    starting_equity: float = settings.PLAN_EQUITY_USD,
    entry_mode: str = ENTRY_MODE_RULE,
    seeds: dict | None = None,
    rule_trade_counts: dict | None = None,
) -> PortfolioResult:
    """把一个币池跑成一个组合结果。``seeds`` / ``rule_trade_counts`` 只有对照组要用。"""
    symbols = tuple(sorted(panel))
    if end_ms is None:
        end_ms = max(daily[-1].open_time_ms + settings.DAY_MS for daily in panel.values() if daily)
    low = start_ms if start_ms is not None else 0

    trades: list[Trade] = []
    for symbol in symbols:
        daily = window_candles(panel[symbol], end_ms)
        if not daily:
            continue
        rng = None
        count = None
        if entry_mode == ENTRY_MODE_RANDOM:
            rng = random.Random((seeds or {}).get(symbol, 0))
            count = (rule_trade_counts or {}).get(symbol)
        result = replay(symbol, daily, params=params, entry_mode=entry_mode, rng=rng, rule_trade_count=count)
        trades.extend(t for t in result.trades if t.entry_ms >= low)

    return PortfolioResult(
        symbols=symbols,
        trades=tuple(trades),
        stats=aggregate(trades, starting_equity=starting_equity),
        params=settings.resolve_params(params),
        window=(low, end_ms),
        entry_mode=entry_mode,
    )


def replay_all(
    panel: dict,
    *,
    params: dict | None = None,
    starting_equity: float = settings.PLAN_EQUITY_USD,
) -> tuple[dict, PortfolioResult]:
    """逐币回放（单币视图）+ 组合汇总（验证视图）。"""
    per_symbol: dict[str, ReplayResult] = {}
    for symbol in sorted(panel):
        per_symbol[symbol] = replay(
            symbol, panel[symbol], params=params, starting_equity=starting_equity
        )
    trades = [trade for result in per_symbol.values() for trade in result.trades]
    portfolio = PortfolioResult(
        symbols=tuple(sorted(panel)),
        trades=tuple(trades),
        stats=aggregate(trades, starting_equity=starting_equity),
        params=settings.resolve_params(params),
        window=(0, 0),
        entry_mode=ENTRY_MODE_RULE,
    )
    return per_symbol, portfolio


# --------------------------------------------------------------------------
# 滚动样本外
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class FoldResult:
    fold: int
    train_window: tuple[int, int]
    test_window: tuple[int, int]
    chosen: dict
    train_trades: int
    train_expectancy: float
    test_trades: int
    test_expectancy: float
    test_profit_factor: float
    test_return_pct: float


@dataclass(frozen=True)
class GateResult:
    key: str
    label: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class ControlResult:
    rule_expectancy: float
    rule_trades: int
    control_mean: float
    control_std: float
    p_value: float
    iterations: int


@dataclass(frozen=True)
class ValidationReport:
    folds: tuple[FoldResult, ...]
    combined_test: ReplayStats
    same_cell_folds: int
    dominant_cell: dict
    control: ControlResult
    gates: tuple[GateResult, ...]
    passed: bool
    panel_start_ms: int
    panel_end_ms: int


def cut_points(panel: dict, folds: int, start_ms: int | None = None) -> list[int]:
    """``folds + 2`` 个等距切点，覆盖 [最早起点, 最晚终点]。

    起点取**所有币里最早**的那个（不是最晚）：第 6.2 节明确说上市晚的币从自己的
    可用起点开始，不剔除，所以不该拿最晚上市的那个币把样本砍短。
    """
    starts = [daily[0].open_time_ms for daily in panel.values() if daily]
    ends = [daily[-1].open_time_ms + settings.DAY_MS for daily in panel.values() if daily]
    low = start_ms if start_ms is not None else min(starts)
    high = max(ends)
    span = high - low
    return [low + span * i // (folds + 1) for i in range(folds + 2)]


def _pick_cell(
    panel: dict,
    grid: Sequence[dict],
    start_ms: int,
    end_ms: int,
    *,
    starting_equity: float,
) -> tuple[dict, PortfolioResult]:
    best: Optional[PortfolioResult] = None
    for cell in grid:
        result = replay_portfolio(
            panel, params=cell, start_ms=start_ms, end_ms=end_ms, starting_equity=starting_equity
        )
        if best is None or result.stats.expectancy > best.stats.expectancy:
            best = result
    assert best is not None
    return best.params, best


def rolling_oos(
    panel: dict,
    *,
    folds: int = settings.OOS_FOLDS,
    grid: Sequence[dict] | None = None,
    start_ms: int | None = None,
    starting_equity: float = settings.PLAN_EQUITY_USD,
    control_iterations: int = settings.CONTROL_PERMUTATIONS,
) -> ValidationReport:
    """滚动样本外 + 5 条通过线 + 对照组，一次跑完。"""
    cells = list(grid) if grid is not None else settings.grid()
    cuts = cut_points(panel, folds, start_ms)

    fold_rows: list[FoldResult] = []
    test_trades: list[Trade] = []
    for index in range(folds):
        train_start, train_end, test_end = cuts[index], cuts[index + 1], cuts[index + 2]
        chosen, train = _pick_cell(
            panel, cells, train_start, train_end, starting_equity=starting_equity
        )
        test = replay_portfolio(
            panel,
            params=chosen,
            start_ms=train_end,
            end_ms=test_end,
            starting_equity=starting_equity,
        )
        test_trades.extend(test.trades)
        fold_rows.append(
            FoldResult(
                fold=index + 1,
                train_window=(train_start, train_end),
                test_window=(train_end, test_end),
                chosen=chosen,
                train_trades=train.stats.trades,
                train_expectancy=train.stats.expectancy,
                test_trades=test.stats.trades,
                test_expectancy=test.stats.expectancy,
                test_profit_factor=test.stats.profit_factor,
                test_return_pct=test.stats.total_return_pct,
            )
        )

    combined = aggregate(test_trades, starting_equity=starting_equity)
    same_cell, dominant = _same_cell(fold_rows)
    control = control_group(
        panel,
        params=None,
        iterations=control_iterations,
        start_ms=start_ms,
        starting_equity=starting_equity,
    )
    gates = evaluate_gates(fold_rows, combined, same_cell, control)
    return ValidationReport(
        folds=tuple(fold_rows),
        combined_test=combined,
        same_cell_folds=same_cell,
        dominant_cell=dominant,
        control=control,
        gates=gates,
        passed=all(gate.passed for gate in gates),
        panel_start_ms=cuts[0],
        panel_end_ms=cuts[-1],
    )


def _same_cell(folds: Sequence[FoldResult]) -> tuple[int, dict]:
    """落在同一格最多的折数。参数可迁移性看的就是这个数。"""
    if not folds:
        return 0, {}
    counts: dict[tuple, int] = {}
    for fold in folds:
        key = tuple(sorted((name, float(value)) for name, value in fold.chosen.items()))
        counts[key] = counts.get(key, 0) + 1
    best_key = max(counts, key=lambda key: counts[key])
    dominant = dict(folds[0].chosen)
    for fold in folds:
        key = tuple(sorted((name, float(value)) for name, value in fold.chosen.items()))
        if key == best_key:
            dominant = dict(fold.chosen)
            break
    return counts[best_key], dominant


def control_group(
    panel: dict,
    *,
    params: dict | None = None,
    iterations: int = settings.CONTROL_PERMUTATIONS,
    start_ms: int | None = None,
    starting_equity: float = settings.PLAN_EQUITY_USD,
) -> ControlResult:
    """第 6.4 节第 5 条的对照组：随机日期入场 + 同样的 ATR 追踪止损。

    每个币的随机入场**笔数与规则组相同**（成交频率不能成为差异来源），用置换分布
    算 p 值：``(更极端的次数 + 1) / (次数 + 1)``。p 小才说明「入场」这部分真的有用；
    如果随机入场也能拿到差不多的期望，收益就全在止损规则上。
    """
    rule = replay_portfolio(
        panel, params=params, start_ms=start_ms, starting_equity=starting_equity
    )
    counts: dict[str, int] = {}
    for symbol in rule.symbols:
        counts[symbol] = sum(1 for trade in rule.trades if trade.symbol == symbol)

    values: list[float] = []
    for index in range(iterations):
        control = replay_portfolio(
            panel,
            params=params,
            start_ms=start_ms,
            starting_equity=starting_equity,
            entry_mode=ENTRY_MODE_RANDOM,
            seeds={symbol: index for symbol in rule.symbols},
            rule_trade_counts=counts,
        )
        values.append(control.stats.expectancy)

    extreme = sum(1 for value in values if value >= rule.stats.expectancy)
    p_value = (extreme + 1) / (iterations + 1)
    return ControlResult(
        rule_expectancy=rule.stats.expectancy,
        rule_trades=rule.stats.trades,
        control_mean=fmean(values) if values else 0.0,
        control_std=pstdev(values) if len(values) > 1 else 0.0,
        p_value=p_value,
        iterations=iterations,
    )


def evaluate_gates(
    folds: Sequence[FoldResult],
    combined: ReplayStats,
    same_cell: int,
    control: ControlResult,
) -> tuple[GateResult, ...]:
    """第 6.4 节的 5 条通过线。全部满足才算通过，任一条不过 -> 第 6.5 节停手。"""
    positive = sum(1 for fold in folds if fold.test_expectancy > 0)
    gates = [
        GateResult(
            key="oos_positive_folds",
            label=f"滚动样本外 {settings.OOS_FOLDS} 折里 test 期望为正 ≥ {settings.OOS_MIN_POSITIVE_FOLDS}",
            passed=positive >= settings.OOS_MIN_POSITIVE_FOLDS,
            detail=f"{positive}/{len(folds)} 折为正",
        ),
        GateResult(
            key="profit_factor",
            label=f"合并 test 集盈亏因子 ≥ {settings.OOS_MIN_PROFIT_FACTOR}",
            passed=combined.profit_factor >= settings.OOS_MIN_PROFIT_FACTOR,
            detail=f"盈亏因子 {combined.profit_factor:.3f}（{combined.trades} 笔）",
        ),
        GateResult(
            key="net_positive",
            label="扣成本后净收益为正（往返 0.3pp）",
            passed=combined.total_return_pct > 0 and combined.expectancy > 0,
            detail=(
                f"净收益 {combined.total_return_pct:+.2f}%，"
                f"单笔期望 {combined.expectancy:+.3f}R"
            ),
        ),
        GateResult(
            key="param_transfer",
            label=f"≥ {settings.OOS_MIN_SAME_CELL_FOLDS}/{len(folds)} 折选中同一格参数",
            passed=same_cell >= settings.OOS_MIN_SAME_CELL_FOLDS,
            detail=f"{same_cell}/{len(folds)} 折落在同一格",
        ),
        GateResult(
            key="control_group",
            label=f"对照组（随机入场）显著更差，p < {settings.CONTROL_ALPHA}",
            passed=control.p_value < settings.CONTROL_ALPHA,
            detail=(
                f"规则期望 {control.rule_expectancy:+.3f}R vs "
                f"随机入场 {control.control_mean:+.3f}R ± {control.control_std:.3f}，"
                f"p = {control.p_value:.3f}"
            ),
        ),
    ]
    return tuple(gates)
