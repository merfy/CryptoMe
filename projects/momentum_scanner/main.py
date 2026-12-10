#!/usr/bin/env python3
"""Crypto Momentum Scanner — 命令行入口（零第三方依赖）。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from projects.momentum_scanner.clients.binance import BinanceClient  # noqa: E402
from projects.momentum_scanner.clients.binance_futures import BinanceFuturesClient  # noqa: E402
from projects.momentum_scanner.clients.coingecko import CoinGeckoClient  # noqa: E402
from projects.momentum_scanner.config import settings  # noqa: E402
from projects.momentum_scanner.services.formatting import format_pct, format_pp, format_rvol, format_usd  # noqa: E402
from projects.momentum_scanner.services.scan_service import DATA_QUALITY_OK, Candidate, ScanService  # noqa: E402
from projects.momentum_scanner.store import snapshot  # noqa: E402


def parse_end_time(value: str) -> int:
    text = value.strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def render_table(candidates: list[Candidate]) -> str:
    header = (
        f"{'交易对':<12}{'名称':<16}{'等级':<10}{'价格':>12}"
        f"{'24h':>10}{'RVOL50':>9}{'市值':>10}{'成交额':>10}{'相对BTC':>10}{'满足':>6}"
    )
    lines = [header, "-" * len(header)]
    for item in candidates:
        name = item.name[:15]
        lines.append(
            f"{item.symbol:<12}{name:<16}{(item.tier or '未入选'):<10}"
            f"{item.price:>12.6g}{format_pct(item.change_24h_pct):>10}"
            f"{format_rvol(item.rvol50):>9}"
            f"{format_usd(item.market_cap_usd):>10}{format_usd(item.quote_volume_24h_usd):>10}"
            f"{format_pp(item.rel_strength_pp):>10}{item.score_text:>6}"
        )
    return "\n".join(lines)


def render_detail(candidates: list[Candidate]) -> str:
    lines: list[str] = []
    for item in candidates:
        lines.append(f"\n{item.symbol} · {item.name}  数据质量: {item.data_quality}")
        for index, condition in enumerate(item.conditions):
            raw = "-" if condition.raw_value is None else f"{condition.raw_value:g}"
            mark = "通过" if condition.passed else "未通过"
            lines.append(
                f"  {index}. {condition.label:<12}{raw:>20}   {condition.threshold_text:<34}{mark}"
            )
        lines.append(f"  总计: {item.score_text}")
        for hit in item.veto:
            lines.append(f"  [{hit.status:<9}] {hit.code}: {hit.detail}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="momentum-scan", description="Crypto Momentum Scanner V1（Ross Crypto 6 条）"
    )
    parser.add_argument("--rvol-basis", choices=("day", "hour"), default=settings.RVOL_BASIS)
    parser.add_argument("--symbols", help="逗号分隔，跳过粗筛直接精算这些交易对")
    parser.add_argument("--end-time", help="ISO8601，按历史时点取 K 线（用于回归）")
    parser.add_argument("--market-caps-file", help="JSON: {baseAsset: 市值USD}，覆盖 CoinGecko")
    parser.add_argument("--no-coingecko", action="store_true", help="跳过 CoinGecko 市值映射")
    parser.add_argument(
        "--no-futures",
        action="store_true",
        help="跳过合约 OI / 资金费率（VETO_LEVERAGE 会一直是 unknown）",
    )
    parser.add_argument("--top", type=int, default=20, help="最多展示多少行")
    parser.add_argument("--out", help="快照输出路径，默认 data/latest_scan.json")
    parser.add_argument("--json", action="store_true", help="直接输出 JSON")
    parser.add_argument("--verbose", action="store_true", help="输出每个候选的逐条明细")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = settings.Settings(
        rvol_basis=args.rvol_basis,
        use_coingecko=not args.no_coingecko,
    )

    binance = BinanceClient(proxy=cfg.proxy)
    coingecko = CoinGeckoClient(api_key=cfg.coingecko_api_key, proxy=cfg.proxy) if cfg.use_coingecko else None
    # 合约数据只用来判定 VETO_LEVERAGE。没有合约的币会自动跳过，不是错误。
    futures = None if args.no_futures else BinanceFuturesClient(proxy=cfg.proxy)

    symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else None
    end_time_ms = parse_end_time(args.end_time) if args.end_time else None
    overrides: dict[str, float] = {}
    if args.market_caps_file:
        overrides = json.loads(Path(args.market_caps_file).read_text(encoding="utf-8"))

    service = ScanService(binance, coingecko, futures=futures, cfg=cfg)
    try:
        result = service.run(symbols=symbols, end_time_ms=end_time_ms, market_overrides=overrides)
    except Exception as exc:
        print(f"扫描失败：{exc}", file=sys.stderr)
        return 1

    if result.no_data:
        # 第 45 节：一个候选都没算出来、错误却积了一堆——数据源没给数据。这时候
        # **不能往下走**：`--out` 会把这份空结果写成看板读的 latest_scan.json，
        # 前端于是显示「强势 0 / 观察 0」，看着像行情转冷（2026-10-11 14:37 那轮
        # HTTP 451 就是这么把看板弄空的）。退出码非 0，qq_brief 也会照实报失败。
        print(
            f"扫描未取到数据：{result.scanned_symbols} 个交易对一个都没算出来，"
            f"{len(result.errors)} 个请求失败。",
            file=sys.stderr,
        )
        for name, message in list(result.errors.items())[:3]:
            print(f"  {name}: {str(message).splitlines()[0][:160]}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(snapshot.result_to_dict(result), ensure_ascii=False, indent=2))
    else:
        print(
            f"RVOL 口径: {result.rvol_basis} | 扫描 {result.scanned_symbols} | "
            f"完整计算 {result.full_computed} | 预筛跳过 {result.prescreened_skipped}"
        )
        if result.excluded_tokenized:
            print(f"（已剔除代币化股票/ETF {len(result.excluded_tokenized)} 个，不是加密资产）")
        print(
            f"5/5 强势候选 {result.strong_count} | 4/5 观察候选 {result.watch_count} | "
            f"数据异常/映射未知 {result.data_issue_count}"
        )
        print(f"BTC 滚动24h涨幅: {format_pct(result.btc_change_24h_pct)}")
        if result.errors:
            print(f"（{len(result.errors)} 条诊断信息，见 --json 输出的 errors 字段）")
        print()
        print(render_table(result.candidates[: args.top]))
        if args.verbose:
            print(render_detail(result.candidates[: args.top]))
        veto_candidates = [c for c in result.candidates if c.blocking_veto_codes]
        if veto_candidates:
            print("\n命中一票否决：")
            for item in veto_candidates:
                print(f"  {item.symbol}: {', '.join(item.blocking_veto_codes)}")
        advisory_candidates = [c for c in result.candidates if c.advisory_veto_codes]
        if advisory_candidates:
            print("\n观察项（不影响等级）：")
            for item in advisory_candidates:
                print(f"  {item.symbol}: {', '.join(item.advisory_veto_codes)}")
        unknown = {code for c in result.candidates for code in c.unknown_veto_codes}
        if unknown:
            print(f"\n数据不足、暂无法判定的否决项: {', '.join(sorted(unknown))}")

    if not args.json:
        # 历史回归（--end-time）是给对照用的，不该覆盖看板读取的 latest_scan.json。
        written = snapshot.write_snapshot(result, write_latest=args.end_time is None)
        if written:
            print(f"\n快照已写入 {written}")
        else:
            print("\n回归结果只写入 data/history/，不覆盖 latest_scan.json")

    if args.out:
        out_path = Path(args.out)
        out_path.write_text(
            json.dumps(snapshot.result_to_dict(result), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        # --json 的 stdout 是给程序读的（qq_brief 直接 json.loads 它），
        # 这行提示必须让开，否则解析报 `Extra data`，扫描白跑一轮。
        print(f"另存为 {out_path}", file=sys.stderr if args.json else sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
