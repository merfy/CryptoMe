#!/usr/bin/env python3
"""M8 回测：拿 data/history/ 里的快照，看候选币后来涨了还是跌了。

回答两个问题：
1. 5/5 强势候选真的比 4/5 观察候选强吗？
2. 8 条一票否决里，哪几条「命中之后确实更差」，哪几条只是在减少样本？

用法：
    python3 backtest.py                                  # data/history/ 全部快照
    python3 backtest.py --hours 24,72 --detail-hours 24
    python3 backtest.py --snapshot data/latest_scan.json
    python3 backtest.py --limit 5                        # 只看最近 5 份快照
    python3 backtest.py --entry                          # 追加「入场时点」报告（docs 23）

需要网络（向 Binance 取扫描之后的 K 线），但不写任何文件。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from statistics import fmean, median

from projects.momentum_scanner.clients.binance import BinanceClient, Candle, parse_candles  # noqa: E402
from projects.momentum_scanner.config import settings  # noqa: E402
from projects.momentum_scanner.services import backtest_service as bt  # noqa: E402
from projects.momentum_scanner.services import label_backtest as lbl  # noqa: E402
from projects.momentum_scanner.services import label_service as labels  # noqa: E402
from projects.momentum_scanner.services.formatting import format_pct  # noqa: E402
from projects.momentum_scanner.store import labels as label_store  # noqa: E402
from projects.momentum_scanner.store import snapshot  # noqa: E402

from crypto_core.paths import SCANNER_DATA_DIR

DATA_DIR = SCANNER_DATA_DIR


def _now_ms() -> int:
    return int(time.time() * 1000)


def parse_hours(text: str) -> tuple[int, ...]:
    values = []
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        value = int(chunk)
        if value <= 0:
            raise argparse.ArgumentTypeError(f"持有周期必须是正整数：{chunk}")
        values.append(value)
    if not values:
        raise argparse.ArgumentTypeError("至少要有一个持有周期")
    return tuple(sorted(set(values)))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="momentum-backtest", description="Crypto Momentum Scanner V1 回测（M8）"
    )
    parser.add_argument("--hours", type=parse_hours, default=bt.HORIZONS_HOURS,
                        help="逗号分隔的持有周期（小时），默认 1,4,24,72")
    parser.add_argument("--detail-hours", type=int, default=24,
                        help="按等级与否决项拆明细用的周期，默认 24")
    parser.add_argument("--snapshot", action="append", default=[],
                        help="指定快照文件，可重复；默认读 data/history/")
    parser.add_argument("--limit", type=int, help="最多回测最近 N 份快照")
    parser.add_argument("--data-dir", default=str(DATA_DIR))
    parser.add_argument("--sweep", action="store_true",
                        help="额外对 VETO_DISTRIBUTION 与 VETO_LEVERAGE 的阈值做敏感性扫描")
    parser.add_argument("--entry", action="store_true",
                        help="额外报告入场时点：T0 追高 vs 等确认 vs 等回踩（docs 23）")
    parser.add_argument("--cost-pct", type=float, default=bt.ROUND_TRIP_COST_PCT,
                        help="一个来回的交易成本（百分点），默认 taker 双边 + 滑点；传 0 看毛收益")
    parser.add_argument("--labels", action="store_true",
                        help="追加 TypeSafe 标签报告（docs 36）：按标签值分两半比收益")
    parser.add_argument("--bootstrap", type=int, default=2000,
                        help="标签报告的块重抽次数，默认 2000；传 0 跳过区间只打点估计")
    return parser


def collect_snapshots(args: argparse.Namespace) -> list[Path]:
    if args.snapshot:
        return [Path(p) for p in args.snapshot]
    paths = list(reversed(snapshot.list_history(Path(args.data_dir))))  # 时间正序
    if args.limit:
        paths = paths[-args.limit :]
    return paths


def make_fetcher(binance: BinanceClient, max_hours: int, failures: list | None = None):
    """按 (symbol, entry_ms) 缓存，避免同一份快照的 4 个周期重复取数。

    取数失败会记进 ``failures``：这类失败会让统计**悄悄少掉一批样本**，最后算出来
    的数字看着完整、其实是另一个子集，所以必须在报告里显式提示。
    """
    cache: dict[tuple[str, int], list[Candle]] = {}

    def fetch(symbol: str, entry_ms: int) -> list[Candle]:
        key = (symbol, entry_ms)
        if key not in cache:
            try:
                rows = binance.klines_history(
                    symbol,
                    "1h",
                    end_time_ms=entry_ms + max_hours * bt.HOUR_MS - 1,
                    total=max_hours,
                )
            except Exception as exc:  # 单个币取不到不该中断整轮回测
                if failures is not None:
                    failures.append((symbol, str(exc)))
                rows = []
            cache[key] = parse_candles(rows)
        return cache[key]

    return fetch


def render_bucket(bucket: bt.Bucket) -> str:
    if not bucket.count:
        return f"样本 0（未到期 {bucket.pending} · 无数据 {bucket.missing}）"
    text = (
        f"样本 {bucket.count}  平均 {format_pct(bucket.avg_return_pct)}"
        f"  中位 {format_pct(bucket.median_return_pct)}  胜率 {bucket.win_rate:.1%}"
        f"  最好 {format_pct(bucket.best_pct)}  最差 {format_pct(bucket.worst_pct)}"
    )
    if bucket.pending or bucket.missing:
        text += f"（另有未到期 {bucket.pending} · 无数据 {bucket.missing}）"
    return text


def render_snapshot(
    path: Path, result, hours_list, fetch, now_ms, dropped: list[str] | None = None,
    cost_pct: float = 0.0,
) -> dict[int, list]:
    print(f"\n快照 {path.name}（数据截止 {result.end_utc or '未知'}）")
    if dropped:
        print(f"  已剔除代币化股票/ETF {len(dropped)} 个：{', '.join(dropped)}")
    strong = sum(1 for c in result.candidates if c.tier == settings.TIER_STRONG)
    watch = sum(1 for c in result.candidates if c.tier == settings.TIER_WATCH)
    print(f"  候选 {len(result.candidates)} 个 · 5/5 强势 {strong} · 4/5 观察 {watch}")

    by_hours: dict[int, list] = {}
    for hours in hours_list:
        outcomes = bt.evaluate(result, fetch, hours, now_ms=now_ms)
        by_hours[hours] = outcomes
        print(f"  {hours:>3}h  {render_bucket(bt.overall(outcomes, cost_pct))}")
    return by_hours


def render_breakdown(title: str, outcomes, hours: int, cost_pct: float = 0.0) -> None:
    print(f"\n{title}（{hours}h）")
    for bucket in bt.by_tier(outcomes, cost_pct):
        print(f"  {bucket.label:<12}{render_bucket(bucket)}")
    for code, hit, clean in bt.by_veto(outcomes, cost_pct):
        print(f"  {code:<22}命中 {render_bucket(hit)}")
        print(f"  {'':<22}未命中 {render_bucket(clean)}")


def render_bucket_short(bucket: bt.Bucket) -> str:
    if not bucket.count:
        return "样本 0"
    return (
        f"样本 {bucket.count}  平均 {format_pct(bucket.avg_return_pct)}"
        f"  胜率 {bucket.win_rate:.1%}"
    )


def render_spread(hit: bt.Bucket, clean: bt.Bucket) -> str:
    """命中组 - 未命中组。规则有价值 = 平均和胜率都是负的。"""
    if not hit.count or not clean.count:
        return "—"
    return (
        f"{hit.avg_return_pct - clean.avg_return_pct:+.2f}pp"
        f" / {(hit.win_rate - clean.win_rate) * 100:+.1f}pp"
    )


def describe(values, cost_pct: float = 0.0) -> str:
    """一组收益的平均 / 中位 / 胜率。入场时点报告里的局部汇总用。"""
    if not values:
        return "—"
    values = [bt.net_return_pct(value, cost_pct) for value in values]
    wins = sum(1 for value in values if value > 0) / len(values)
    return (
        f"平均 {format_pct(fmean(values))}  中位 {format_pct(median(values))}"
        f"  胜率 {wins:.1%}"
    )


def collect_entry_profiles(result, fetch, now_ms: int, window: int = bt.ENTRY_WINDOW_HOURS):
    """一份快照里所有候选的入场画像。周期没走完的整份快照跳过，和 evaluate() 一致。"""
    if not result.end_utc:
        return []
    entry_ms = bt.parse_utc_ms(result.end_utc)
    if entry_ms + window * bt.HOUR_MS > now_ms:
        return []
    profiles = []
    for candidate in result.candidates:
        profile = bt.entry_profile(
            candidate.symbol,
            candidate.tier,
            candidate.price,
            fetch(candidate.symbol, entry_ms),
            entry_ms,
            window,
        )
        if profile:
            profiles.append(profile)
    return profiles


def render_entry_report(profiles, window: int, cost_pct: float = 0.0) -> None:
    """入场时点报告：同一批样本上只换入场价，结算价固定。"""
    print(f"\n入场时点（{window}h 窗口 · 结算价一律取窗口最后一根 1h K 线的收盘 · docs 23）")
    print(f"  成本假设：一个来回减 {cost_pct:.2f}pp（T0 市价按 taker 双边 + 滑点估；"
          f"挂限价实际是 maker，这里一视同仁，偏保守）")
    levels = "/".join(f"-{pct:g}%" for pct in bt.ENTRY_PULLBACK_PCTS)
    for tier, group in bt.group_by_tier(profiles):
        high = median([p.mfe_pct for p in group])
        low = median([p.mae_pct for p in group])
        reach = "/".join(
            f"{sum(1 for p in group if p.pullback_pct.get(pct) is not None) / len(group):.0%}"
            for pct in bt.ENTRY_PULLBACK_PCTS
        )
        print(f"\n  {tier}（n={len(group)}）")
        print(
            f"    路径：盘中最高(中位) {format_pct(high)} · 盘中最低(中位) {format_pct(low)}"
            f" · 曾跌破 {levels} 的占 {reach}"
        )
        for label, key in bt.ENTRY_METHODS:
            row = bt.summarise_entry(group, key, label, cost_pct)
            if not row.count:
                print(f"    {label:<34}（没有成交样本）")
                continue
            values = [v for v in (bt.entry_values(p, key) for p in group) if v is not None]
            text = describe(values, cost_pct)
            if row.count < row.total:
                text += f"  成交率 {row.count / row.total:.0%}"
            print(f"    {label:<34}{text}")

    candidates = [
        profile
        for tier, group in bt.group_by_tier(profiles)
        if tier in (settings.TIER_STRONG, settings.TIER_WATCH)
        for profile in group
    ]
    if not candidates:
        return
    print("\n  等回踩的代价：没成交的那批后来怎么样了（只看候选）")
    for pct in bt.ENTRY_PULLBACK_PCTS:
        filled = [p for p in candidates if p.pullback_pct.get(pct) is not None]
        missed = [p for p in candidates if p.pullback_pct.get(pct) is None]
        print(
            f"    挂 -{pct:g}%：成交 {len(filled)}/{len(candidates)}"
            f" · 成交组 {describe([p.pullback_pct[pct] for p in filled], cost_pct)}"
        )
        if missed:
            print(f"  {'':<11}没成交 {len(missed)} 个（它们 T0 市价的收益）"
                  f"{describe([p.market_pct for p in missed], cost_pct)}")


def render_sweep(outcomes, hours: int, cost_pct: float = 0.0) -> None:
    """VETO_DISTRIBUTION 的阈值敏感性：现在这一档到底是不是最合适的。

    只在「已经拿到收益」的样本上算——未到期的样本混进来会让每一档的样本数
    各不相同，看着像口径不一致，其实是比较对象不同。
    """
    usable = [o for o in outcomes if o.return_pct is not None]
    excluded = len(outcomes) - len(usable)
    print(f"\nVETO_DISTRIBUTION 阈值敏感性（{hours}h）")
    note = f"  样本 {len(usable)} 个"
    if excluded:
        note += f"（已剔出 {excluded} 个未到期 / 无数据的候选）"
    print(note)
    histogram = bt.signal_histogram(usable)
    print("  信号数分布：" + " · ".join(f"{k} 项 {v}" for k, v in histogram.items()))
    print(f"  {'阈值':<11}{'命中组':<42}{'未命中组':<42}差值(平均/胜率)")
    for threshold, hit, clean in bt.sweep_distribution_threshold(usable, cost_pct=cost_pct):
        mark = "←当前 " if threshold == settings.DISTRIBUTION_MIN_HITS else "      "
        print(
            f"  >={threshold} 项 {mark}{render_bucket_short(hit):<42}"
            f"{render_bucket_short(clean):<42}{render_spread(hit, clean)}"
        )
    print("  单个信号：")
    for signal, hit, clean in bt.by_signal(usable, cost_pct):
        print(
            f"    {signal:<9}{render_bucket_short(hit):<42}"
            f"{render_bucket_short(clean):<42}{render_spread(hit, clean)}"
        )


def render_leverage_sweep(outcomes, hours: int, cost_pct: float = 0.0) -> None:
    """VETO_LEVERAGE 的两个阈值分别扫一遍。

    规则本身是「OI >= 50% **且** 费率 >= +0.10%」的与条件，实测触发率只有约 1%
    （docs 19.7）：等二元命中攒够样本要 ~65 份快照，不现实。所以这里拆成两个
    单变量扫描——「OI 高」和「费率极端」各自有没有区分度——先回答更基本的问题。
    """
    oi_rows = bt.sweep_leverage_oi(outcomes, cost_pct=cost_pct)
    funding_rows = bt.sweep_leverage_funding(outcomes, cost_pct=cost_pct)
    oi_n = oi_rows[0][1].count + oi_rows[0][2].count if oi_rows else 0
    funding_n = funding_rows[0][1].count + funding_rows[0][2].count if funding_rows else 0

    print(f"\nVETO_LEVERAGE 阈值敏感性（{hours}h，单变量）")
    print(f"  可用样本：有 OI 数据 {oi_n} 个 · 有资金费率数据 {funding_n} 个")
    if not oi_n:
        print("  没有样本带合约数据——只有 2026-10-07 之后落盘的快照才有，见 docs 19.5。")
        return
    for title, rows, current in (
        ("24h OI 变化", oi_rows, settings.OI_CHANGE_24H_MIN_PCT),
        ("8h 资金费率", funding_rows, settings.FUNDING_8H_MIN_PCT),
    ):
        print(f"  {title}：")
        for threshold, hit, clean in rows:
            mark = "←当前 " if threshold == current else "      "
            print(
                f"    >= {threshold:<6g}{mark}{render_bucket_short(hit):<40}"
                f"{render_bucket_short(clean):<40}{render_spread(hit, clean)}"
            )


def _render_label_line(summary) -> str:
    """一行一个标签：低半 / 高半 / 差 / 区间 / 秩相关。"""
    def side(part):
        if not part.count:
            return "  —  "
        return f"{part.count:>3} 个 {format_pct(part.avg_return_pct)}/{part.win_rate:.0%}"
    if summary.threshold is None:
        return f"  {summary.field:<34}（{summary.note}）"
    if summary.diff_pp is None:
        return f"  {summary.field:<34}阈 {summary.threshold:<6.3f}⚠ {summary.note}"
    ci = (
        f"[{summary.ci_low:+.2f}, {summary.ci_high:+.2f}]"
        if summary.ci_low is not None
        else "—"
    )
    rho = f"{summary.rho:+.2f}" if summary.rho is not None else "—"
    verdict = "✅ 区间不过 0" if summary.decisive else "  区间含 0"
    return (
        f"  {summary.field:<34}阈 {summary.threshold:<6.3f}"
        f"低半 {side(summary.low)}   高半 {side(summary.high)}"
        f"   差 {summary.diff_pp:+.2f}pp 95%CI {ci}  ρ {rho}  {verdict}"
        + (f"  ⚠ {summary.note}" if summary.note else "")
    )


def render_label_report(rows, snapshots: int, cost_pct: float, bootstrap: int) -> None:
    """TypeSafe 标签分桶（docs 36）。

    和 `--sweep` 那类报告的区别：这里比的是**标签值**，不是命中与否，所以一半样本
    必然在「低半」、一半在「高半」——不存在「这个标签几乎不触发」那种问题。
    代价是它永远能算出两个数，哪怕标签完全是噪声：所以要盯着区间，别看差值。
    """
    print("\nTypeSafe 标签分桶（按标签值的全样本中位数切两半 · docs 36）")
    if not rows:
        print("  没有可用样本。先跑 label_candidates.py 打标签，"
              "而且这些快照的 24h 收益要已经到期。")
        return
    print(
        f"  样本 {len(rows)} 个 · 独立时点 {snapshots} 个 · 成本一个来回减 "
        f"{cost_pct:.2f}pp · 块重抽 {bootstrap} 次"
    )
    print(
        "  p_* 是 Jev 给的概率，**不是胜率**；胜率是「均值/胜率」那一列，"
        "由这批语料的实际后续收益算出来。"
    )
    print("  「差」= 高半均值 − 低半均值（含成本）。ρ 是标签值与收益的秩相关。")
    print(
        f"  只有 {lbl.MIN_SNAPSHOTS_FOR_VERDICT} 个以上独立时点、且区间不过 0 的标签"
        f"才值得往界面上放。"
    )

    order = [(field, kind) for field, _question_id, kind in labels.LABEL_FIELDS]
    order.append((lbl.BASELINE_FIELD, "baseline"))
    for field, kind in order:
        if not any(field in row.labels for row in rows):
            continue
        summary = lbl.summarise(rows, field, kind, iterations=bootstrap)
        prefix = "对照" if field == lbl.BASELINE_FIELD else "    "
        print(_render_label_line(summary).replace("  ", f"{prefix}  ", 1))
    print(
        "  对照那一行是关键：它是**不用 Jev**、只按扫描时刻的 24h 涨幅切两半的结果。"
        "Jev 的标签要好过它才算真的带来了新信息。"
    )


BAND_LABELS = {
    "micro_cap": "micro <100M",
    "small_cap": "small <1B",
    "mid_cap": "mid <10B",
    "large_cap": "large >=10B",
}


def _band_label(band: str) -> str:
    return BAND_LABELS.get(band, band)


def _stratified_lines(summary) -> list[str]:
    """一个标签的分层结果：一行汇总，后面每个能切开的市值档一行。"""
    prefix = "对照" if summary.field == lbl.BASELINE_FIELD else "    "
    if summary.pooled_diff_pp is None:
        return [f"{prefix}  {summary.field:<34}（{summary.note}）"]

    rho = f"{summary.cap_rho:+.2f}" if summary.cap_rho is not None else "—"
    verdict = "✅ 区间不过 0" if summary.decisive else "  区间含 0"
    lines = [
        f"{prefix}  {summary.field:<34}汇总 n={summary.included} "
        f"差 {summary.pooled_diff_pp:+.2f}pp 95%CI "
        f"[{summary.ci_low:+.2f}, {summary.ci_high:+.2f}]  "
        f"ρ(标签,ln市值) {rho}  {verdict}"
    ]
    for band in summary.bands:
        if band.diff_pp is None:
            continue
        lines.append(
            f"        {_band_label(band.band):<13} n={band.count:<4}"
            f"阈 {band.threshold:<6.3f}"
            f"低 {band.low.count:>3} {format_pct(band.low.avg_return_pct)}/{band.low.win_rate:.0%}"
            f"   高 {band.high.count:>3} {format_pct(band.high.avg_return_pct)}/{band.high.win_rate:.0%}"
            f"   差 {band.diff_pp:+.2f}pp"
        )
    return lines


def render_stratified_report(rows, bootstrap: int) -> None:
    """控制市值的分桶（docs 37）。

    上面那张表按全样本中位数切，切出来的两半可能一边全是微盘。这一节改成**档内**
    切：每个市值档按该档自己的标签中位数切两半，再按样本数加权汇总——比的是
    「同样大小的币里，标签高的那半更好吗」。代价是每档只剩几十条，区间会变宽。
    """
    if not rows:
        return
    print("\n  按市值档分层（档内按该档自己的标签中位数切两半，再按样本数加权 · docs 37）")
    print(
        "    上一张表的三个显著标签都和市值共线（docs 36.6），所以市值必须先消掉；"
        "ρ(标签,ln市值) 越接近 ±1 说明这个标签本身就越像市值的代理。"
        "独立时点数同上（档内比较不会因为分层而变多）。"
    )
    order = [(field, kind) for field, _question_id, kind in labels.LABEL_FIELDS]
    order.append((lbl.BASELINE_FIELD, "baseline"))
    for field, _kind in order:
        if not any(field in row.labels for row in rows):
            continue
        for line in _stratified_lines(lbl.stratified(rows, field, iterations=bootstrap)):
            print(line)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = collect_snapshots(args)
    if not paths:
        print(f"没有可回测的快照（{args.data_dir}/history/ 是空的）。先跑 main.py 攒几份。")
        return 1

    cfg = settings.Settings()
    binance = BinanceClient(proxy=cfg.proxy)
    failures: list = []
    span = max(max(args.hours), bt.ENTRY_WINDOW_HOURS) if args.entry else max(args.hours)
    fetch = make_fetcher(binance, span, failures)
    # 用真实当前时间判断周期是否走完：不传的话 evaluate() 会把还没到期的周期
    # 当成「周期已走完但取不到 K 线」，报告里就会把「未到期」写成「无数据」。
    now_ms = _now_ms()

    collected: list = []
    entry_profiles: list = []
    dropped_total = 0
    label_rows: list = []
    label_snapshots = 0
    label_index = label_store.by_snapshot(label_store.load(args.data_dir)) if args.labels else {}
    for path in paths:
        try:
            result = snapshot.read_snapshot(path)
        except (OSError, ValueError, KeyError) as exc:
            print(f"\n跳过 {path.name}：{exc}", file=sys.stderr)
            continue
        result.candidates, dropped = bt.drop_tokenized(result.candidates)
        dropped_total += len(dropped)
        try:
            by_hours = render_snapshot(
                path, result, args.hours, fetch, now_ms, dropped, args.cost_pct
            )
        except ValueError as exc:
            print(f"\n跳过 {path.name}：{exc}", file=sys.stderr)
            continue
        collected.extend(by_hours.get(args.detail_hours, []))
        if args.labels and path.stem in label_index:
            rows = lbl.build_rows(
                by_hours.get(args.detail_hours, []),
                label_index[path.stem],
                path.stem,
                args.cost_pct,
            )
            if rows:
                label_snapshots += 1
            label_rows.extend(rows)
        if args.entry:
            entry_profiles.extend(collect_entry_profiles(result, fetch, now_ms))

    if dropped_total:
        print(
            f"\n注：语料里共剔除 {dropped_total} 个代币化股票/ETF 样本——它们涨跌跟的是"
            f"美股，不是加密资产，2026-10-07 起不再进候选池（docs 19.6）。"
        )
    if failures:
        print(
            f"\n!! 有 {len(failures)} 次取 K 线失败，下面的统计只覆盖取到数的样本，"
            f"不要当成完整结论（第一条失败：{failures[0][0]} {failures[0][1][:80]}）"
        )

    if collected:
        title = "汇总" if len(paths) == 1 else f"汇总（{len(paths)} 份快照）"
        print(
            f"\n成本假设：一个来回减 {args.cost_pct:.2f}pp"
            f"（taker 单边 {settings.TAKER_FEE_PCT:g}% + 滑点单边 {settings.SLIPPAGE_PCT:g}%，"
            f"改 --cost-pct；传 0 看毛收益）"
        )
        render_breakdown(title, collected, args.detail_hours, args.cost_pct)
        if args.sweep:
            render_sweep(collected, args.detail_hours, args.cost_pct)
            render_leverage_sweep(collected, args.detail_hours, args.cost_pct)
    if entry_profiles:
        render_entry_report(entry_profiles, bt.ENTRY_WINDOW_HOURS, args.cost_pct)
    if args.labels:
        render_label_report(label_rows, label_snapshots, args.cost_pct, args.bootstrap)
        render_stratified_report(label_rows, args.bootstrap)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
