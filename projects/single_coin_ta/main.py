#!/usr/bin/env python3
"""单币技术面 — 命令行入口（零第三方依赖，Python 3.9+）。

五个子命令，对应 docs/03 第 5.5 节：

    analyze  单币当前状态与信号（可选落盘快照）
    analyze-scan 读扫描器当轮候选币，逐个分析（每日扫描任务调用）
    download 把日线归档拉到本地缓存
    replay   单币或组合的 point-in-time 回放
    validate 预注册的滚动样本外 + 对照组（第 6 节），结果是证据，会落盘

口径提醒：`replay` / `validate` 一律**只读本地缓存**（只有缓存整个缺失时才下载一次），
想补新数据用 `download` 子命令或显式给 `--refresh`。
回放的入场价是第 t+1 根开盘，判定只用第 t 根及之前的已收盘 K 线（第 4.2 / 6.6 节）。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

from crypto_core.paths import SCANNER_DATA_DIR
from projects.single_coin_ta.clients.binance import VisionKlineClient, closed_candles  # noqa: E402
from projects.single_coin_ta.config import settings  # noqa: E402
from projects.single_coin_ta.services import formatting as fmt  # noqa: E402
from projects.single_coin_ta.services import plan_service, replay_service, signal_service, validation_service  # noqa: E402
from projects.single_coin_ta.store import signals as signal_store  # noqa: E402


# 扫描器每天写下的那份快照（docs/01 的 `data/scanner/latest_scan.json`）。`analyze-scan`
# 默认读它，把当轮候选币逐个过一遍单币规则 —— docs/03 第 1.3 节写的集成点。
DEFAULT_SCAN_PATH = SCANNER_DATA_DIR / "latest_scan.json"


# --------------------------------------------------------------------------
# 参数与日期
# --------------------------------------------------------------------------


def parse_day(value: str) -> date:
    return datetime.strptime(value.strip(), "%Y-%m-%d").date()


def day_ms(value: date) -> int:
    return int(datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp() * 1000)


def parse_params(text: str | None) -> dict:
    """`KEY=VALUE,KEY=VALUE` → 覆盖字典。值按已有默认值的类型解析。"""
    overrides: dict = {}
    for chunk in (text or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise SystemExit(f"--params 要写成 KEY=VALUE：{chunk!r}")
        key, _, raw = chunk.partition("=")
        key = key.strip()
        if key not in settings.DEFAULT_PARAMS:
            raise SystemExit(f"未知参数 {key}；可用的有 {', '.join(settings.DEFAULT_PARAMS)}")
        default = settings.DEFAULT_PARAMS[key]
        overrides[key] = type(default)(float(raw)) if isinstance(default, float) else int(raw)
    return overrides


def symbol_list(text: str | None) -> list[str]:
    if text:
        symbols = [item.strip().upper() for item in text.split(",") if item.strip()]
    else:
        symbols = list(settings.DEFAULT_SYMBOLS)
    return [symbol for symbol in symbols if not settings.is_excluded_symbol(symbol)]


# --------------------------------------------------------------------------
# 取数
# --------------------------------------------------------------------------


def load_panel(
    client: VisionKlineClient,
    symbols: list[str],
    *,
    refresh: bool,
    start: date | None,
    verbose: bool,
) -> dict:
    """`{symbol: 已收盘日线}`。缺缓存的币下载一次，一个币取不到就跳过并出声。

    **只有 `refresh=True` 或缓存整个缺失时才联网。** 早先这里还挂了「落后一天就补」，
    结果每次 `replay` 都把全部历史从头重拉一遍（`download()` 不增量），既慢又违背
    「回放只读缓存」的约定。要不要补新数据交给 `download` 子命令和 `--refresh` 决定。
    """
    panel: dict = {}
    now_ms = int(time.time() * 1000)
    for symbol in symbols:
        daily = client.load(symbol)
        if refresh or not daily:
            try:
                client.download(symbol, start=start, verbose=verbose)
            except Exception as exc:  # noqa: BLE001 —— 单个币取不到不该拖垮整批
                print(f"  {symbol}: 取数失败，跳过（{exc}）", file=sys.stderr)
                continue
            daily = client.load(symbol)
        # 裁剪只在数据入口做一次（第 5.3 节的约定），下游一律收已收盘序列。
        daily = closed_candles(daily, settings.DAY_MS, now_ms)
        if start is not None:
            low = day_ms(start)
            daily = [candle for candle in daily if candle.open_time_ms >= low]
        if daily:
            panel[symbol] = daily
    return panel


# --------------------------------------------------------------------------
# analyze
# --------------------------------------------------------------------------


def render_signal(signal) -> str:
    regime = signal.regime
    lines = [
        f"{signal.symbol} · 截至 {fmt.format_date(signal.as_of_ms)}（日线，只用到已收盘 K 线）",
        f"  阶段  {regime.state}   允许做多: {'是' if regime.tradable else '否'}",
        f"  信号  {'触发' if signal.triggered else '未触发'}"
        f"   通道上沿 {fmt.format_price(signal.donchian_upper)}"
        f"   参考入场 {fmt.format_price(signal.entry_price)}",
        f"  止损  {fmt.format_price(signal.stop_price)}"
        f"（距离 {fmt.format_pct(signal.stop_distance_pct)}）"
        f"   ATR {fmt.format_price(signal.atr)}",
    ]
    if signal.veto_codes:
        lines.append(f"  一票否决  {', '.join(signal.veto_codes)}")
    lines.append("  判定依据:")
    lines.extend(f"    - {note}" for note in regime.reasons)
    lines.extend(f"    - {note}" for note in signal.notes)
    return "\n".join(lines)


def render_plan(signal) -> str:
    plan = plan_service.plan_position(signal.symbol, signal.entry_price, signal.stop_price)
    if plan is None:
        return "  仓位  不给计划（信号未触发、或止损距离不合法）"
    lines = [
        f"  仓位  {fmt.format_usd(plan.notional_usd)}（{plan.quantity:,.6g} 个）"
        f"  受限于「{plan.binding}」  打满亏损 {fmt.format_usd(plan.risk_usd)}"
    ]
    lines.extend(f"    - {note}" for note in plan.notes)
    return "\n".join(lines)


def cmd_analyze(client: VisionKlineClient, args: argparse.Namespace) -> int:
    symbol = args.symbol.upper()
    daily = client.candles(symbol, refresh=not args.no_refresh, verbose=args.verbose)
    btc_daily = None
    if symbol != settings.REGIME_RS_BENCHMARK:
        btc_daily = client.load(settings.REGIME_RS_BENCHMARK) or None
    params = parse_params(args.params)
    signal = signal_service.evaluate(
        symbol, daily, btc_daily=btc_daily, params=params
    )

    if args.json:
        print(json.dumps(signal_store.signal_to_dict(signal, params=params), ensure_ascii=False, indent=2))
    else:
        print(render_signal(signal))
        if not signal.veto_codes:
            print(render_plan(signal))
    if args.save:
        path = signal_store.write_signal(signal, params=params)
        print(f"快照已落盘: {path}", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------
# analyze-scan
# --------------------------------------------------------------------------


def scan_candidate_symbols(path: Path) -> list[str]:
    """读扫描器快照里的 ``candidates[].symbol``，去重保序。

    候选过滤（稳定币 / 杠杆代币 / 代币化股票）扫描器那边已经做过一遍，这里照单全收：
    两边各自再过滤一次只会把口径越描越糊，而且本模块的符号级过滤会把 JUP 这类
    正常币误杀成杠杆代币。
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"读不到扫描快照 {path}：{exc}")
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    if not isinstance(candidates, list):
        raise SystemExit(f"扫描快照里没有 candidates 列表：{path}")
    symbols: list[str] = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        symbol = str(item.get("symbol") or "").strip().upper()
        if symbol and symbol not in symbols:
            symbols.append(symbol)
    return symbols


def cmd_analyze_scan(client: VisionKlineClient, args: argparse.Namespace) -> int:
    """把扫描器当轮候选币逐个过一遍单币规则，各落一份快照。

    结果**只作研究参考**：规则 v0.1 未通过预注册验证（第 9.4 节），所以它不进扫描器
    的筛选与排序，只给候选表添一列读数。单个币取不到数据就跳过，不拖垮整批。
    """
    scan_path = Path(args.scan)
    symbols = scan_candidate_symbols(scan_path)
    print(f"候选 {len(symbols)} 个 → 单币技术面批量分析（{scan_path}）")

    benchmark = settings.REGIME_RS_BENCHMARK
    if benchmark not in symbols:
        # 基准也顺手刷新：单币页上那只 BTC 才不会越看越旧。
        symbols.append(benchmark)
    params = parse_params(args.params)

    btc_daily = None
    if any(symbol != benchmark for symbol in symbols):
        try:
            btc_daily = client.candles(
                benchmark, refresh=not args.no_refresh, verbose=args.verbose
            )
        except Exception as exc:  # noqa: BLE001 —— 基准取不到只是少一个读数
            print(f"  {benchmark}: 基准取数失败，跳过相对 BTC（{exc}）", file=sys.stderr)

    analyzed = 0
    for symbol in symbols:
        try:
            daily = client.candles(symbol, refresh=not args.no_refresh, verbose=args.verbose)
        except Exception as exc:  # noqa: BLE001 —— 单个币取不到不该拖垮整批
            print(f"  {symbol:<12}取数失败，跳过（{exc}）", file=sys.stderr)
            continue
        if not daily:
            print(f"  {symbol:<12}没有可用日线，跳过", file=sys.stderr)
            continue
        signal = signal_service.evaluate(symbol, daily, btc_daily=btc_daily, params=params)
        if args.save:
            signal_store.write_signal(signal, params=params)
        analyzed += 1
        stop = "-" if signal.stop_distance_pct is None else f"{abs(signal.stop_distance_pct):.2f}%"
        print(
            f"  {symbol:<12}{signal.regime.state}　"
            f"{'触发' if signal.triggered else '未触发'}　止损距离 {stop}"
        )

    if analyzed == 0:
        print("一个都没分析出来", file=sys.stderr)
        return 1
    where = signal_store.DEFAULT_DATA_DIR / "signals" if args.save else "（未落盘）"
    print(f"完成 {analyzed}/{len(symbols)} 个；快照目录 {where}")
    return 0


# --------------------------------------------------------------------------
# download
# --------------------------------------------------------------------------


def cmd_download(client: VisionKlineClient, args: argparse.Namespace) -> int:
    symbols = symbol_list(args.symbols) if (args.symbols or not args.symbol) else [args.symbol.upper()]
    start = parse_day(args.start) if args.start else None
    print(f"下载 {len(symbols)} 个交易对的 {settings.SINGLE_INTERVAL} 日线 → {client.data_dir}")
    for symbol in symbols:
        try:
            client.download(symbol, start=start, verbose=True)
        # 单个币失败（归档缺失、坏 zip、重试打光）不该拖垮整批，打印出来接着跑。
        except Exception as exc:  # noqa: BLE001
            print(f"  {symbol:<12}失败: {exc}", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------
# replay
# --------------------------------------------------------------------------


def render_stats(stats, header: str) -> str:
    return "\n".join(
        [
            header,
            f"  笔数 {stats.trades}   胜率 {stats.win_rate:.1%}"
            f"   单笔期望 {stats.expectancy:+.3f}R   盈亏因子 {stats.profit_factor:.3f}",
            f"  净收益 {stats.total_return_pct:+.2f}%   最大回撤 {stats.max_drawdown_pct:.2f}%"
            f"   （往返成本 {stats.net_cost_pp:.2f}pp 已扣）",
        ]
    )


def cmd_replay(client: VisionKlineClient, args: argparse.Namespace) -> int:
    symbols = symbol_list(args.symbols or args.symbol)
    start = parse_day(args.start) if args.start else None
    end = parse_day(args.end) if args.end else None
    params = parse_params(args.params)
    panel = load_panel(client, symbols, refresh=args.refresh, start=None, verbose=args.verbose)
    if not panel:
        print("没有可回放的币（缓存为空，先跑 download）", file=sys.stderr)
        return 1
    low = day_ms(start) if start else None
    high = day_ms(end) if end else None

    portfolio = validation_service.replay_portfolio(
        panel, params=params, start_ms=low, end_ms=high
    )
    if args.json:
        print(json.dumps(_portfolio_payload(portfolio, params), ensure_ascii=False, indent=2))
        return 0

    per_symbol, _ = validation_service.replay_all(panel, params=params)
    for symbol in sorted(per_symbol):
        stats = per_symbol[symbol].stats
        print(
            f"  {symbol:<12}笔数 {stats.trades:>3}   期望 {stats.expectancy:+.3f}R"
            f"   盈亏因子 {stats.profit_factor:>7.3f}   净收益 {stats.total_return_pct:+7.2f}%"
        )
    print()
    print(render_stats(portfolio.stats, f"组合（{len(panel)} 个币）"))
    print(f"  参数 {json.dumps(settings.resolve_params(params), ensure_ascii=False)}")
    return 0


def _portfolio_payload(portfolio, params: dict) -> dict:
    return {
        "symbols": list(portfolio.symbols),
        "window": list(portfolio.window),
        "params": dict(settings.resolve_params(params)),
        "rule_version": settings.RULE_VERSION,
        "stats": {
            "trades": portfolio.stats.trades,
            "win_rate": portfolio.stats.win_rate,
            "expectancy": portfolio.stats.expectancy,
            "profit_factor": portfolio.stats.profit_factor,
            "max_drawdown_pct": portfolio.stats.max_drawdown_pct,
            "total_return_pct": portfolio.stats.total_return_pct,
            "net_cost_pp": portfolio.stats.net_cost_pp,
        },
    }


# --------------------------------------------------------------------------
# validate
# --------------------------------------------------------------------------

# 表格里只印网格真正在变的那四个参数，用短名；全名太长会把折表撑歪。
_PARAM_SHORT = {
    "REGIME_MA_LONG_BARS": "MA",
    "ENTRY_DONCHIAN_BARS": "DC",
    "EXIT_STOP_ATR_MULT": "STOP",
    "EXIT_TRAIL_ATR_MULT": "TRAIL",
}


def _cell_text(chosen: dict) -> str:
    return " ".join(
        f"{_PARAM_SHORT[key]}={chosen[key]:g}"
        for key in settings.PARAM_GRID
        if key in chosen
    )


def cmd_validate(client: VisionKlineClient, args: argparse.Namespace) -> int:
    symbols = symbol_list(args.symbols)
    start = parse_day(args.start) if args.start else None
    panel = load_panel(client, symbols, refresh=args.refresh, start=start, verbose=args.verbose)
    if len(panel) < 2:
        print("组合验证至少要两个币的缓存（先跑 download）", file=sys.stderr)
        return 1
    print(f"验证币池 {len(panel)} 个：{', '.join(sorted(panel))}")
    print(f"参数网格 {len(settings.grid())} 格，滚动样本外 {args.folds} 折，对照组 {args.iterations} 次置换")

    report = validation_service.rolling_oos(
        panel,
        folds=args.folds,
        start_ms=day_ms(start) if start else None,
        control_iterations=args.iterations,
    )
    payload = _validation_payload(report)
    if not args.no_save:
        path = _save_report(payload)
        print(f"报告已落盘: {path}")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print()
    print(f"{'折':<4}{'训练期期望':>12}{'测试期期望':>12}{'测试期PF':>10}{'测试期收益':>12}  选中参数")
    for fold in report.folds:
        print(
            f"{fold.fold:<4}{fold.train_expectancy:>+12.3f}{fold.test_expectancy:>+12.3f}"
            f"{fold.test_profit_factor:>10.3f}{fold.test_return_pct:>+11.2f}%  {_cell_text(fold.chosen)}"
        )
    print()
    print(render_stats(report.combined_test, "合并测试集"))
    print(
        f"  同格折数 {report.same_cell_folds}/{len(report.folds)}"
        f"   对照组：规则 {report.control.rule_expectancy:+.3f}R vs "
        f"随机入场 {report.control.control_mean:+.3f}R ± {report.control.control_std:.3f}"
        f"   p = {report.control.p_value:.3f}"
    )
    print()
    for gate in report.gates:
        print(f"  [{'通过' if gate.passed else '未通过'}] {gate.label} —— {gate.detail}")
    print()
    if report.passed:
        print("结论：通过全部通过线。参数优化（grid 之外）可以作为下一步，但仍要独立样本外。")
    else:
        print("结论：未通过。按第 6.5 节的止损线，就此停手——不调参重试、不换币池、不换周期。")
    return 0 if report.passed else 2


def _validation_payload(report) -> dict:
    return {
        "rule_version": settings.RULE_VERSION,
        "panel_start_ms": report.panel_start_ms,
        "panel_end_ms": report.panel_end_ms,
        "folds": [
            {
                "fold": fold.fold,
                "train_window": list(fold.train_window),
                "test_window": list(fold.test_window),
                "chosen": dict(fold.chosen),
                "train_trades": fold.train_trades,
                "train_expectancy": fold.train_expectancy,
                "test_trades": fold.test_trades,
                "test_expectancy": fold.test_expectancy,
                "test_profit_factor": fold.test_profit_factor,
                "test_return_pct": fold.test_return_pct,
            }
            for fold in report.folds
        ],
        "combined_test": {
            "trades": report.combined_test.trades,
            "win_rate": report.combined_test.win_rate,
            "expectancy": report.combined_test.expectancy,
            "profit_factor": report.combined_test.profit_factor,
            "max_drawdown_pct": report.combined_test.max_drawdown_pct,
            "total_return_pct": report.combined_test.total_return_pct,
            "net_cost_pp": report.combined_test.net_cost_pp,
        },
        "same_cell_folds": report.same_cell_folds,
        "dominant_cell": dict(report.dominant_cell),
        "control": {
            "rule_expectancy": report.control.rule_expectancy,
            "rule_trades": report.control.rule_trades,
            "control_mean": report.control.control_mean,
            "control_std": report.control.control_std,
            "p_value": report.control.p_value,
            "iterations": report.control.iterations,
        },
        "gates": [
            {"key": gate.key, "label": gate.label, "passed": gate.passed, "detail": gate.detail}
            for gate in report.gates
        ],
        "passed": report.passed,
    }


def _save_report(payload: dict) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    directory = settings.DATA_DIR / "validation"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{stamp}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="main.py", description="单币技术面分析（docs/03）")
    parser.add_argument("--verbose", action="store_true", help="打印每个币的取数细节")
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze = subparsers.add_parser("analyze", help="单币当前状态与信号")
    analyze.add_argument("symbol")
    analyze.add_argument("--params", help="KEY=VALUE,KEY=VALUE（默认用第 4.6 节的预注册值）")
    analyze.add_argument("--json", action="store_true", help="按 JSON 输出")
    analyze.add_argument("--save", action="store_true", help="落盘到 data/signals/<SYMBOL>/")
    analyze.add_argument("--no-refresh", action="store_true", help="只用本地缓存，不联网")
    analyze.set_defaults(func=cmd_analyze)

    analyze_scan = subparsers.add_parser(
        "analyze-scan", help="扫描器候选币逐个分析并落盘（每日扫描任务调用）"
    )
    analyze_scan.add_argument(
        "--scan", default=str(DEFAULT_SCAN_PATH), help="扫描器快照路径（默认 data/latest_scan.json）"
    )
    analyze_scan.add_argument("--params", help="KEY=VALUE,KEY=VALUE（默认用第 4.6 节的预注册值）")
    analyze_scan.add_argument("--save", action="store_true", help="落盘到 data/signals/<SYMBOL>/")
    analyze_scan.add_argument("--no-refresh", action="store_true", help="只用本地缓存，不联网")
    analyze_scan.set_defaults(func=cmd_analyze_scan)

    download = subparsers.add_parser("download", help="拉日线归档到本地缓存")
    download.add_argument("symbol", nargs="?", help="单个交易对")
    download.add_argument("--symbols", help="逗号分隔；缺省用文档 6.2 的默认币池")
    download.add_argument("--start", help="YYYY-MM-DD，默认从 2017-08 起")
    download.set_defaults(func=cmd_download)

    replay = subparsers.add_parser("replay", help="point-in-time 回放")
    replay.add_argument("symbol", nargs="?", help="单个交易对")
    replay.add_argument("--symbols", help="组合回放：逗号分隔")
    replay.add_argument("--start", help="YYYY-MM-DD")
    replay.add_argument("--end", help="YYYY-MM-DD")
    replay.add_argument("--params", help="KEY=VALUE,KEY=VALUE")
    replay.add_argument("--refresh", action="store_true", help="回放前先联网补数据")
    replay.add_argument("--json", action="store_true")
    replay.set_defaults(func=cmd_replay)

    validate = subparsers.add_parser("validate", help="预注册的滚动样本外 + 对照组")
    validate.add_argument("--symbols", help="逗号分隔；缺省用文档 6.2 的默认币池")
    validate.add_argument("--start", help="YYYY-MM-DD，默认用各币可得的最长历史")
    validate.add_argument("--folds", type=int, default=settings.OOS_FOLDS)
    validate.add_argument(
        "--iterations", type=int, default=settings.CONTROL_PERMUTATIONS, help="对照组置换次数"
    )
    validate.add_argument("--refresh", action="store_true", help="验证前先联网补数据")
    validate.add_argument("--no-save", action="store_true", help="不落盘验证报告")
    validate.add_argument("--json", action="store_true")
    validate.set_defaults(func=cmd_validate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    client = VisionKlineClient()
    return args.func(client, args)


if __name__ == "__main__":
    raise SystemExit(main())
