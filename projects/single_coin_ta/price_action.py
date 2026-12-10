"""CLI：Brando 风格价格行为策略的研究原型（docs/05）。"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from projects.single_coin_ta.clients.binance import VisionKlineClient, closed_candles
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import price_action_service as pa
from projects.single_coin_ta.services import price_action_validation as pav
from projects.single_coin_ta.services import price_action_v2_service as pa2
from projects.single_coin_ta.services import price_action_v2_validation as pav2


DEFAULT_SYMBOLS = settings.DEFAULT_SYMBOLS


def _load(
    symbols: list[str], *, refresh: bool, now_ms: int | None = None
) -> dict[str, list]:
    client = VisionKlineClient()
    loaded: dict[str, list] = {}
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    for symbol in symbols:
        candles = (
            client.candles(symbol, refresh=True, verbose=True)
            if refresh
            else client.load(symbol)
        )
        closed = closed_candles(candles, now_ms=now_ms)
        if closed:
            loaded[symbol] = closed
    return loaded


def _start_index(candles: list, start: str | None) -> int:
    if not start:
        return 0
    target = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    target_ms = int(target.timestamp() * 1000)
    for index, candle in enumerate(candles):
        if candle.open_time_ms >= target_ms:
            return index
    return len(candles)


def _fmt_date(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def _parse_start_ms(start: str) -> int:
    target = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int(target.timestamp() * 1000)


def _cached_symbols() -> list[str]:
    directory = settings.MARKET_DATA_DIR / "klines" / settings.SINGLE_INTERVAL
    return sorted(path.stem for path in Path(directory).glob("*.csv"))


def _cmd_analyze(args: argparse.Namespace, service) -> int:
    data = _load([args.symbol, settings.REGIME_RS_BENCHMARK], refresh=not args.no_refresh)
    candles = data.get(args.symbol, [])
    btc = data.get(settings.REGIME_RS_BENCHMARK, [])
    if not candles:
        print(f"{args.symbol}: 没有缓存日线")
        return 1
    if not btc and args.symbol != settings.REGIME_RS_BENCHMARK:
        print("缺少 BTCUSDT，无法计算市场过滤")
        return 1
    if args.symbol == settings.REGIME_RS_BENCHMARK:
        btc = candles
    setup, levels, atr = service.analyze_latest(args.symbol, candles, btc)
    latest = candles[-1]
    result = {
        "symbol": args.symbol,
        "as_of": _fmt_date(latest.open_time_ms),
        "close": latest.close,
        "atr14": atr,
        "levels": [
            {
                "price": level.price,
                "touches": level.touches,
                "support_touches": level.support_touches,
                "resistance_touches": level.resistance_touches,
                "timeframes": level.timeframes,
            }
            for level in levels
        ],
        "setup": None,
        "rule_version": service.RULE_VERSION,
    }
    if setup:
        result["setup"] = {
            "kind": setup.kind,
            "entry_after_close": latest.close,
            "stop": setup.stop_price,
            "stop_distance_pct": setup.stop_distance_pct,
            "target": setup.target_price,
            "reward_risk": setup.reward_risk,
            "risk_budget_pct": setup.risk_budget_pct,
            "risk_pct": setup.risk_pct,
            "position_pct": setup.position_pct,
            "market_state": setup.market_state,
            "notes": setup.notes,
        }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(
        f"{args.symbol}  {result['as_of']}  收盘 {latest.close:g}  "
        f"ATR14 {atr:g}"
    )
    for level in levels:
        print(
            f"  水平位 {level.price:g}  触碰 {level.touches} "
            f"(支撑 {level.support_touches} / 阻力 {level.resistance_touches}) "
            f"{'/'.join(level.timeframes)}"
        )
    if setup is None:
        print("  信号：无")
    else:
        print(
            f"  信号：{setup.kind}  止损 {setup.stop_price:g} "
            f"({setup.stop_distance_pct:.2f}%)  目标 {setup.target_price:g} "
            f"{setup.reward_risk:.2f}R  预算风险 {setup.risk_budget_pct:.2f}%  "
            f"实际风险 {setup.risk_pct:.3f}%  名义仓位 {setup.position_pct:.2f}%"
        )
        print(f"  环境：{setup.market_state}")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    return _cmd_analyze(args, pa)


def cmd_analyze_v2(args: argparse.Namespace) -> int:
    return _cmd_analyze(args, pa2)


def _cmd_replay(args: argparse.Namespace, service) -> int:
    symbols = [part.strip().upper() for part in args.symbols.split(",") if part.strip()]
    needed = list(dict.fromkeys([*symbols, settings.REGIME_RS_BENCHMARK]))
    data = _load(needed, refresh=not args.no_refresh)
    btc = data.get(settings.REGIME_RS_BENCHMARK, [])
    if not btc:
        print("缺少 BTCUSDT，无法计算市场过滤")
        return 1
    params = service.Params()
    all_trades: list[pa.Trade] = []
    for symbol in symbols:
        candles = data.get(symbol, [])
        if not candles:
            print(f"{symbol}: 跳过（无缓存）")
            continue
        start_index = _start_index(candles, args.start)
        trades = service.simulate_symbol(
            symbol, candles, btc, params=params, start_index=start_index
        )
        all_trades.extend(trades)
        summary = pa.summarize(trades)
        print(
            f"{symbol:<12} {summary.trades:4d} 笔  "
            f"胜率 {summary.win_rate:5.1f}%  期望 {summary.expectancy_r:+.3f}R  "
            f"PF {summary.profit_factor:.3f}"
        )
    summary = pa.summarize(all_trades)
    payload = {
        "rule_version": service.RULE_VERSION,
        "start": args.start,
        "symbols": symbols,
        "summary": {
            "trades": summary.trades,
            "wins": summary.wins,
            "win_rate": summary.win_rate,
            "expectancy_r": summary.expectancy_r,
            "profit_factor": summary.profit_factor,
            "total_r": summary.total_r,
            "max_drawdown_r": summary.max_drawdown_r,
            "avg_holding_days": summary.avg_holding_days,
            "risk_budget_return_sum_pct": summary.net_return_pct,
            "by_year": [
                {"year": year, "trades": count, "expectancy_r": expectancy}
                for year, count, expectancy in summary.by_year
            ],
        },
        "trades": [
            {
                "symbol": trade.symbol,
                "setup": trade.setup,
                "entry": _fmt_date(trade.entry_ms),
                "exit": _fmt_date(trade.exit_ms),
                "entry_price": trade.entry_price,
                "exit_price": trade.exit_price,
                "stop": trade.stop_price,
                "target": trade.target_price,
                "net_return_pct": trade.net_return_pct,
                "r_multiple": trade.r_multiple,
                "risk_pct": trade.risk_pct,
                "exit_reason": trade.exit_reason,
            }
            for trade in sorted(all_trades, key=lambda trade: trade.entry_ms)
        ],
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            f"\n合计 {summary.trades} 笔  胜率 {summary.win_rate:.1f}%  "
            f"期望 {summary.expectancy_r:+.3f}R  PF {summary.profit_factor:.3f}  "
            f"累计 {summary.total_r:+.1f}R  MaxDD {summary.max_drawdown_r:.1f}R"
        )
        print("分年：")
        for year, count, expectancy in summary.by_year:
            print(f"  {year}  {count:3d} 笔  {expectancy:+.3f}R")
        print("注意：这是研究回放，不是组合净值；未含资金费率、事件数据和前向纸面交易。")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    return _cmd_replay(args, pa)


def cmd_replay_v2(args: argparse.Namespace) -> int:
    return _cmd_replay(args, pa2)


def cmd_validate(args: argparse.Namespace) -> int:
    symbols = (
        _cached_symbols()
        if args.all_cached
        else [
            part.strip().upper()
            for part in args.symbols.split(",")
            if part.strip()
        ]
    )
    needed = list(dict.fromkeys([*symbols, settings.REGIME_RS_BENCHMARK]))
    data = _load(needed, refresh=not args.no_refresh)
    btc = data.get(settings.REGIME_RS_BENCHMARK, [])
    if not btc:
        print("缺少 BTCUSDT，无法计算市场过滤")
        return 1
    panel = {
        symbol: data[symbol]
        for symbol in symbols
        if symbol in data
    }
    if not panel:
        print("没有可用于验证的日线缓存")
        return 1
    report = pav.validate(
        panel,
        btc,
        start_ms=_parse_start_ms(args.start),
        folds=args.folds,
        iterations=args.iterations,
        seed=args.seed,
    )

    if args.json:
        payload = {
            "rule_version": pa.RULE_VERSION,
            "start": _fmt_date(report.start_ms),
            "end": _fmt_date(report.end_ms - 1),
            "symbols": report.symbols,
            "parameters": pa.Params().__dict__,
            "combined": {
                "trades": report.combined.trades,
                "wins": report.combined.wins,
                "win_rate": report.combined.win_rate,
                "expectancy_r": report.combined.expectancy_r,
                "profit_factor": report.combined.profit_factor,
                "total_r": report.combined.total_r,
                "max_drawdown_r": report.combined.max_drawdown_r,
                "risk_budget_return_sum_pct": report.combined.net_return_pct,
                "by_year": [
                    {
                        "year": year,
                        "trades": count,
                        "expectancy_r": expectancy,
                    }
                    for year, count, expectancy in report.combined.by_year
                ],
            },
            "folds": [
                {
                    "fold": fold.fold,
                    "start": _fmt_date(fold.start_ms),
                    "end": _fmt_date(fold.end_ms - 1),
                    "trades": fold.trades,
                    "expectancy_r": fold.expectancy_r,
                    "profit_factor": fold.profit_factor,
                    "total_r": fold.total_r,
                }
                for fold in report.folds
            ],
            "by_symbol": [
                {
                    "symbol": symbol,
                    "trades": count,
                    "expectancy_r": expectancy,
                }
                for symbol, count, expectancy in report.by_symbol
            ],
            "no_market_filter": {
                "trades": report.no_market_filter.trades,
                "expectancy_r": report.no_market_filter.expectancy_r,
                "profit_factor": report.no_market_filter.profit_factor,
                "total_r": report.no_market_filter.total_r,
            },
            "placebo": {
                "iterations": report.placebo.iterations,
                "rule_expectancy_r": report.placebo.rule_expectancy,
                "rule_trades": report.placebo.rule_trades,
                "control_mean_r": report.placebo.control_mean,
                "control_std_r": report.placebo.control_std,
                "mean_control_trades": report.placebo.mean_control_trades,
                "p_value": report.placebo.p_value,
            },
            "best_year_removed_expectancy_r": (
                report.best_year_removed_expectancy
            ),
            "max_symbol_profit_share": report.max_symbol_profit_share,
            "gates": [
                {
                    "key": gate.key,
                    "label": gate.label,
                    "passed": gate.passed,
                    "detail": gate.detail,
                }
                for gate in report.gates
            ],
            "passed": report.passed,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if report.passed else 2

    print(
        f"区间 {_fmt_date(report.start_ms)} → "
        f"{_fmt_date(report.end_ms - 1)}  币种 {len(report.symbols)}"
    )
    print(
        f"组合 {report.combined.trades} 笔  胜率 "
        f"{report.combined.win_rate:.1f}%  期望 "
        f"{report.combined.expectancy_r:+.3f}R  PF "
        f"{report.combined.profit_factor:.3f}  累计 "
        f"{report.combined.total_r:+.1f}R"
    )
    print("分折：")
    for fold in report.folds:
        print(
            f"  {_fmt_date(fold.start_ms)} → {_fmt_date(fold.end_ms - 1)}  "
            f"{fold.trades:3d} 笔  {fold.expectancy_r:+.3f}R  "
            f"PF {fold.profit_factor:.3f}"
        )
    print("分币：")
    for symbol, count, expectancy in report.by_symbol:
        print(f"  {symbol:<12} {count:3d} 笔  {expectancy:+.3f}R")
    print(
        f"无 BTC 过滤  {report.no_market_filter.trades} 笔  "
        f"期望 {report.no_market_filter.expectancy_r:+.3f}R  "
        f"PF {report.no_market_filter.profit_factor:.3f}"
    )
    print(
        f"随机水平位平移  {report.placebo.iterations} 次  "
        f"每次 {report.placebo.mean_control_trades:.0f} 笔  "
        f"对照均值 {report.placebo.control_mean:+.3f}R  "
        f"p={report.placebo.p_value:.3f}"
    )
    print("通过线：")
    for gate in report.gates:
        print(
            f"  [{'通过' if gate.passed else '未过'}] "
            f"{gate.label}  {gate.detail}"
        )
    print("结论：", "通过" if report.passed else "未通过")
    return 0 if report.passed else 2


def cmd_validate_v2(args: argparse.Namespace) -> int:
    symbols = (
        _cached_symbols()
        if args.all_cached
        else [
            part.strip().upper()
            for part in args.symbols.split(",")
            if part.strip()
        ]
    )
    needed = list(dict.fromkeys([*symbols, settings.REGIME_RS_BENCHMARK]))
    data = _load(needed, refresh=not args.no_refresh)
    btc = data.get(settings.REGIME_RS_BENCHMARK, [])
    if not btc:
        print("缺少 BTCUSDT，无法计算市场过滤")
        return 1
    panel = {
        symbol: data[symbol]
        for symbol in symbols
        if symbol in data
    }
    if not panel:
        print("没有可用于验证的日线缓存")
        return 1
    report = pav2.validate(
        panel,
        btc,
        start_ms=_parse_start_ms(args.start),
        folds=args.folds,
        iterations=args.iterations,
        seed=args.seed,
    )

    if args.json:
        payload = {
            "rule_version": pa2.RULE_VERSION,
            "start": _fmt_date(report.start_ms),
            "end": _fmt_date(report.end_ms - 1),
            "symbols": report.symbols,
            "parameters": pa2.Params().__dict__,
            "combined": {
                "trades": report.combined.trades,
                "wins": report.combined.wins,
                "win_rate": report.combined.win_rate,
                "expectancy_r": report.combined.expectancy_r,
                "profit_factor": report.combined.profit_factor,
                "total_r": report.combined.total_r,
                "max_drawdown_r": report.combined.max_drawdown_r,
                "risk_budget_return_sum_pct": report.combined.net_return_pct,
                "by_year": [
                    {
                        "year": year,
                        "trades": count,
                        "expectancy_r": expectancy,
                    }
                    for year, count, expectancy in report.combined.by_year
                ],
            },
            "folds": [
                {
                    "fold": fold.fold,
                    "start": _fmt_date(fold.start_ms),
                    "end": _fmt_date(fold.end_ms - 1),
                    "trades": fold.trades,
                    "expectancy_r": fold.expectancy_r,
                    "profit_factor": fold.profit_factor,
                    "total_r": fold.total_r,
                }
                for fold in report.folds
            ],
            "by_symbol": [
                {
                    "symbol": symbol,
                    "trades": count,
                    "expectancy_r": expectancy,
                }
                for symbol, count, expectancy in report.by_symbol
            ],
            "no_market_filter": {
                "trades": report.no_market_filter.trades,
                "expectancy_r": report.no_market_filter.expectancy_r,
                "profit_factor": report.no_market_filter.profit_factor,
                "total_r": report.no_market_filter.total_r,
            },
            "level_placebo": {
                "iterations": report.level_placebo.iterations,
                "rule_expectancy_r": report.level_placebo.rule_expectancy,
                "rule_trades": report.level_placebo.rule_trades,
                "control_mean_r": report.level_placebo.control_mean,
                "control_std_r": report.level_placebo.control_std,
                "mean_control_trades": (
                    report.level_placebo.mean_control_trades
                ),
                "p_value": report.level_placebo.p_value,
            },
            "entry_placebo": {
                "iterations": report.entry_placebo.iterations,
                "rule_expectancy_r": report.entry_placebo.rule_expectancy,
                "rule_trades": report.entry_placebo.rule_trades,
                "control_mean_r": report.entry_placebo.control_mean,
                "control_std_r": report.entry_placebo.control_std,
                "mean_control_trades": (
                    report.entry_placebo.mean_control_trades
                ),
                "p_value": report.entry_placebo.p_value,
            },
            "best_year_removed_expectancy_r": (
                report.best_year_removed_expectancy
            ),
            "max_symbol_profit_share": report.max_symbol_profit_share,
            "gates": [
                {
                    "key": gate.key,
                    "label": gate.label,
                    "passed": gate.passed,
                    "detail": gate.detail,
                }
                for gate in report.gates
            ],
            "passed": report.passed,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if report.passed else 2

    print(
        f"区间 {_fmt_date(report.start_ms)} → "
        f"{_fmt_date(report.end_ms - 1)}  币种 {len(report.symbols)}"
    )
    print(
        f"组合 {report.combined.trades} 笔  胜率 "
        f"{report.combined.win_rate:.1f}%  期望 "
        f"{report.combined.expectancy_r:+.3f}R  PF "
        f"{report.combined.profit_factor:.3f}  累计 "
        f"{report.combined.total_r:+.1f}R"
    )
    print("分折：")
    for fold in report.folds:
        print(
            f"  {_fmt_date(fold.start_ms)} → {_fmt_date(fold.end_ms - 1)}  "
            f"{fold.trades:3d} 笔  {fold.expectancy_r:+.3f}R  "
            f"PF {fold.profit_factor:.3f}"
        )
    print("分币：")
    for symbol, count, expectancy in report.by_symbol:
        print(f"  {symbol:<12} {count:3d} 笔  {expectancy:+.3f}R")
    print(
        f"无 BTC 过滤  {report.no_market_filter.trades} 笔  "
        f"期望 {report.no_market_filter.expectancy_r:+.3f}R  "
        f"PF {report.no_market_filter.profit_factor:.3f}"
    )
    print(
        f"随机水平位平移  {report.level_placebo.iterations} 次  "
        f"每次 {report.level_placebo.mean_control_trades:.0f} 笔  "
        f"对照均值 {report.level_placebo.control_mean:+.3f}R  "
        f"p={report.level_placebo.p_value:.3f}"
    )
    print(
        f"随机入场  {report.entry_placebo.iterations} 次  "
        f"每次 {report.entry_placebo.mean_control_trades:.0f} 笔  "
        f"对照均值 {report.entry_placebo.control_mean:+.3f}R  "
        f"p={report.entry_placebo.p_value:.3f}"
    )
    print("通过线：")
    for gate in report.gates:
        print(
            f"  [{'通过' if gate.passed else '未过'}] "
            f"{gate.label}  {gate.detail}"
        )
    print("结论：", "通过" if report.passed else "未通过")
    return 0 if report.passed else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Brando 价格行为策略研究原型")
    sub = parser.add_subparsers(dest="command", required=True)
    analyze = sub.add_parser("analyze", help="输出单币最新水平位和信号")
    analyze.add_argument("symbol")
    analyze.add_argument("--no-refresh", action="store_true", help="只读本地缓存")
    analyze.add_argument("--json", action="store_true")
    analyze.set_defaults(func=cmd_analyze)
    replay = sub.add_parser("replay", help="多币历史回放")
    replay.add_argument(
        "--symbols",
        default="BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT",
        help="逗号分隔的 USDT 现货交易对",
    )
    replay.add_argument("--start", help="YYYY-MM-DD")
    replay.add_argument("--no-refresh", action="store_true", help="只读本地缓存")
    replay.add_argument("--json", action="store_true")
    replay.set_defaults(func=cmd_replay)
    validate = sub.add_parser("validate", help="预注册 5 折与对照组验证")
    validate.add_argument(
        "--symbols",
        default=",".join(DEFAULT_SYMBOLS),
        help="逗号分隔的固定主流币池",
    )
    validate.add_argument(
        "--all-cached",
        action="store_true",
        help="使用 klines/1d 下的全部本地币种",
    )
    validate.add_argument("--start", default="2021-01-01")
    validate.add_argument("--folds", type=int, default=5)
    validate.add_argument("--iterations", type=int, default=100)
    validate.add_argument("--seed", type=int, default=20_261_105)
    validate.add_argument(
        "--no-refresh", action="store_true", help="只读本地缓存"
    )
    validate.add_argument("--json", action="store_true")
    validate.set_defaults(func=cmd_validate)
    analyze_v2 = sub.add_parser(
        "analyze-v2", help="输出 v0.2 单币最新水平位和信号"
    )
    analyze_v2.add_argument("symbol")
    analyze_v2.add_argument(
        "--no-refresh", action="store_true", help="只读本地缓存"
    )
    analyze_v2.add_argument("--json", action="store_true")
    analyze_v2.set_defaults(func=cmd_analyze_v2)
    replay_v2 = sub.add_parser("replay-v2", help="v0.2 多币历史回放")
    replay_v2.add_argument(
        "--symbols",
        default="BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT",
        help="逗号分隔的 USDT 现货交易对",
    )
    replay_v2.add_argument("--start", help="YYYY-MM-DD")
    replay_v2.add_argument(
        "--no-refresh", action="store_true", help="只读本地缓存"
    )
    replay_v2.add_argument("--json", action="store_true")
    replay_v2.set_defaults(func=cmd_replay_v2)
    validate_v2 = sub.add_parser(
        "validate-v2", help="v0.2 预注册 5 折与双对照组验证"
    )
    validate_v2.add_argument(
        "--symbols",
        default=",".join(DEFAULT_SYMBOLS),
        help="逗号分隔的固定主流币池",
    )
    validate_v2.add_argument(
        "--all-cached",
        action="store_true",
        help="使用 klines/1d 下的全部本地币种",
    )
    validate_v2.add_argument("--start", default="2021-01-01")
    validate_v2.add_argument("--folds", type=int, default=5)
    validate_v2.add_argument("--iterations", type=int, default=500)
    validate_v2.add_argument("--seed", type=int, default=20_261_105)
    validate_v2.add_argument(
        "--no-refresh", action="store_true", help="只读本地缓存"
    )
    validate_v2.add_argument("--json", action="store_true")
    validate_v2.set_defaults(func=cmd_validate_v2)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

