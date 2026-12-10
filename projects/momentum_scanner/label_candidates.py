#!/usr/bin/env python3
"""给历史快照里的候选打 TypeSafe 语义标签，攒成 ``data/labels/labels.jsonl``。

为什么要单独一个脚本、而不是扫描时顺手打：标签是**离线语料**。扫描时打一次要
跟着扫描的尾部延迟走，而且旧快照就再也补不上了；离线跑还能随时重打（换 model、
改问题）。而且只有先攒下标签，才谈得上「拿实际后续收益去检验这个标签有没有用」。

用法：
    export TYPESAFE_API_KEY=...                     # 仓库里不存 key
    python3 label_candidates.py --limit 3           # 先拿 3 份快照试水
    python3 label_candidates.py                     # data/history/ 全部
    python3 label_candidates.py --dry-run           # 只打印状态，不调 API

重跑安全：按 (快照, 交易对) 去重，已经打过的直接跳过。需要网络：向 Binance 取
扫描时刻之前的 1h K 线，向 TypeSafe 发判别请求。
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from projects.momentum_scanner import backtest as btc  # noqa: E402  （复用 collect_snapshots：口径只留一份）
from projects.momentum_scanner.clients.binance import BinanceClient, parse_candles  # noqa: E402
from projects.momentum_scanner.clients.typesafe import TypeSafeClient, TypeSafeError  # noqa: E402
from projects.momentum_scanner.config import settings  # noqa: E402
from projects.momentum_scanner.services import backtest_service as bt  # noqa: E402
from projects.momentum_scanner.services import label_service as labels  # noqa: E402
from projects.momentum_scanner.store import labels as label_store  # noqa: E402
from projects.momentum_scanner.store import snapshot  # noqa: E402

from crypto_core.paths import SCANNER_DATA_DIR

DATA_DIR = SCANNER_DATA_DIR


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="momentum-label", description="给候选打 TypeSafe 语义标签（docs 36）"
    )
    parser.add_argument("--snapshot", action="append", default=[],
                        help="指定快照文件，可重复；默认读 data/history/")
    parser.add_argument("--limit", type=int, help="最多处理最近 N 份快照")
    parser.add_argument("--data-dir", default=str(DATA_DIR))
    parser.add_argument("--workers", type=int, default=settings.LABEL_WORKERS,
                        help=f"并发请求数，默认 {settings.LABEL_WORKERS}")
    parser.add_argument("--dry-run", action="store_true",
                        help="只打印要发的状态（打前两份快照的第一个候选），不调 API、不写文件")
    parser.add_argument("--print-state", action="store_true",
                        help="每份快照打印一条状态样例，方便核对口径")
    return parser


def candles_before(binance: BinanceClient, symbol: str, entry_ms: int) -> list:
    """T0 之前 ``LABEL_LOOKBACK_HOURS`` 根 1h K 线（不含 T0 那一根未收盘的）。"""
    rows = binance.klines_history(
        symbol,
        "1h",
        end_time_ms=entry_ms - 1,
        total=settings.LABEL_LOOKBACK_HOURS,
    )
    return parse_candles(rows)


def label_one(
    client: TypeSafeClient,
    binance: BinanceClient,
    result,
    candidate,
    snapshot_name: str,
) -> tuple[labels.LabelRecord | None, str | None]:
    """打一条标签。返回 (记录, 跳过原因)——两个都是 None 不可能发生。"""
    entry_ms = bt.parse_utc_ms(result.end_utc)
    try:
        candles = candles_before(binance, candidate.symbol, entry_ms)
    except Exception as exc:  # 单个币取不到不该中断整批
        return None, f"取 K 线失败：{exc}"

    features = labels.microstructure(candles)
    if features is None:
        return None, f"窗口只有 {len(candles)} 根 1h K 线，不够 {labels.MIN_LOOKBACK_HOURS} 根"

    state = labels.build_state(
        candidate, features, btc_change_24h_pct=result.btc_change_24h_pct
    )
    try:
        payload = client.evaluate(state, labels.QUESTIONS)
    except TypeSafeError as exc:
        return None, str(exc)

    answers = labels.parse_answers(payload)
    if not answers:
        return None, "响应里没有任何认识的答案"

    usage = payload.get("usage") or {}
    record = labels.LabelRecord(
        snapshot=snapshot_name,
        symbol=candidate.symbol,
        tier=candidate.tier,
        entry_price=candidate.price,
        model=payload.get("model") or client.model,
        labeled_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        labels=answers,
        usage={
            "input_tokens": int(usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("output_tokens") or 0),
        },
    )
    return record, None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    data_dir = Path(args.data_dir)
    paths = btc.collect_snapshots(args)
    if not paths:
        print(f"没有可打标签的快照（{data_dir}/history/ 是空的）。先跑 main.py 攒几份。")
        return 1

    cfg = settings.Settings()
    binance = BinanceClient(proxy=cfg.proxy)
    existing = label_store.load(data_dir)
    client = TypeSafeClient(api_key=cfg.typesafe_api_key, proxy=None)

    if args.dry_run:
        printed = 0
        for path in paths:
            result = snapshot.read_snapshot(path)
            result.candidates, _ = bt.drop_tokenized(result.candidates)
            picked = _pick(result)
            if not picked:
                continue
            candidate = picked[0]
            features = labels.microstructure(
                candles_before(binance, candidate.symbol, bt.parse_utc_ms(result.end_utc))
            )
            print(f"\n=== {path.stem} {candidate.symbol} ===")
            print(json.dumps(
                labels.build_state(candidate, features or {}, btc_change_24h_pct=result.btc_change_24h_pct),
                ensure_ascii=False, indent=2,
            ))
            printed += 1
            if printed >= 2:
                break
        print("\n（--dry-run：没有调用 API，也没有写文件）")
        return 0

    todo: list[tuple[str, Any, Any]] = []
    skipped_existing = 0
    for path in paths:
        try:
            result = snapshot.read_snapshot(path)
        except (OSError, ValueError, KeyError) as exc:
            print(f"跳过 {path.name}：{exc}", file=sys.stderr)
            continue
        if not result.end_utc:
            print(f"跳过 {path.name}：快照没有 end_utc，定位不了 T0", file=sys.stderr)
            continue
        result.candidates, _ = bt.drop_tokenized(result.candidates)
        for candidate in _pick(result):
            if f"{path.stem}:{candidate.symbol}" in existing:
                skipped_existing += 1
                continue
            todo.append((path.stem, result, candidate))

    print(
        f"待打标签 {len(todo)} 个候选 · 已有 {len(existing)} 条（本轮跳过 {skipped_existing}）"
        f" · 快照 {len(paths)} 份 · 并发 {args.workers}"
    )
    if not todo:
        print("没有新的候选要打。")
        return 0

    written = 0
    skipped: dict[str, int] = {}
    tokens_in = tokens_out = 0
    samples_printed = 0

    def run(item):
        name, result, candidate = item
        return (item, *label_one(client, binance, result, candidate, name))

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for item, record, reason in pool.map(run, todo):
            name, _result, candidate = item
            if record is None:
                key = (reason or "未知原因").split("：")[0]
                skipped[key] = skipped.get(key, 0) + 1
                print(f"  跳过 {name} {candidate.symbol}：{reason}", file=sys.stderr)
                continue
            label_store.append(record, data_dir)
            written += 1
            tokens_in += record.usage.get("input_tokens", 0)
            tokens_out += record.usage.get("output_tokens", 0)
            if args.print_state and samples_printed < 3:
                samples_printed += 1
                print(f"  样例 {name} {candidate.symbol}：{json.dumps(record.labels, ensure_ascii=False)}")

    target = label_store.label_path(data_dir)
    print(f"\n写入 {written} 条 → {target}")
    if skipped:
        detail = " · ".join(f"{key} {count}" for key, count in sorted(skipped.items()))
        print(f"跳过 {sum(skipped.values())} 个：{detail}")
    print(f"token 用量：输入 {tokens_in:,} · 输出 {tokens_out:,}（本轮）")
    return 0


def _pick(result):
    """只给「强势候选 / 观察候选」打标签——未入选的币不在决策范围里，打了也是白花钱。"""
    return [
        candidate
        for candidate in result.candidates
        if candidate.tier in (settings.TIER_STRONG, settings.TIER_WATCH)
        and candidate.price and candidate.price > 0
    ]


if __name__ == "__main__":
    raise SystemExit(main())
