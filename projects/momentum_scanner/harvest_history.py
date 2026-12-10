#!/usr/bin/env python3
"""按天补历史快照：找出 data/history/ 里缺的日期，跑一份全市场回放补上。

给定时任务用，所以刻意做成**幂等 + 自愈**的：

- 「某天已有快照」直接跳过，重复调用不会写出重复样本。
- 只认真正落盘的快照文件。跑失败不留痕迹，下次自然重试。
- 但一格连续失败 ``--max-attempts`` 次就不再重试，免得一个永远补不上的日期
  把后面的日期全堵住。失败计数记在 ``data/history/.harvest_state.json``。

用法::

    python3 harvest_history.py --dry-run     # 只列出还缺哪些日期
    python3 harvest_history.py               # 补最早缺的那一格
    python3 harvest_history.py --limit 3     # 连续补 3 格

需要网络，每格约 1~2 分钟（全市场 490 个交易对的历史粗筛）。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from crypto_core.paths import REPO_ROOT, SCANNER_DATA_DIR

HERE = Path(__file__).resolve().parent
DATA_DIR = SCANNER_DATA_DIR
HISTORY_DIR = DATA_DIR / "history"
STATE_FILE = HISTORY_DIR / ".harvest_state.json"

# 补哪一刻：用 UTC 12:00 当入场时点，和已有的 09:00 / 12:00 快照都不冲突。
SLOT_HOUR_UTC = 12


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"failures": {}}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def covered_dates() -> set[str]:
    """已经有哪些 UTC 日期有快照。日期粒度：一天一份就够。"""
    covered: set[str] = set()
    for path in HISTORY_DIR.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        end_utc = payload.get("end_utc")
        if not end_utc:
            continue
        try:
            moment = datetime.fromisoformat(str(end_utc).replace("Z", "+00:00"))
        except ValueError:
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        covered.add(moment.astimezone(timezone.utc).date().isoformat())
    return covered


def now_utc() -> datetime:
    """当前时间。单独抽出来是为了测试里能注入固定时钟。"""
    return datetime.now(timezone.utc)


def missing_slots(days: int, now: datetime | None = None) -> list[datetime]:
    """窗口内还没有快照的日期，按时间正序。今天不算——24h 周期还没走完。"""
    now = now or now_utc()
    today = now.date()
    covered = covered_dates()
    slots: list[datetime] = []
    for offset in range(days, 0, -1):
        day = today - timedelta(days=offset)
        if day.isoformat() in covered:
            continue
        slots.append(
            datetime(day.year, day.month, day.day, SLOT_HOUR_UTC, tzinfo=timezone.utc)
        )
    return slots


def run_slot(slot: datetime, timeout: int) -> bool:
    """跑一次回放。返回 True 表示快照确实落盘了。"""
    stamp = slot.strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[harvest] 回放 {stamp} …", flush=True)
    before = {path.name for path in HISTORY_DIR.glob("*.json")}
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "projects.momentum_scanner.main", "--end-time", stamp],
            cwd=str(REPO_ROOT),
            timeout=timeout,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired:
        print(f"[harvest] {stamp} 超时（{timeout}s）", file=sys.stderr)
        return False

    new_files = {path.name for path in HISTORY_DIR.glob("*.json")} - before
    if proc.returncode != 0 or not new_files:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        print(f"[harvest] {stamp} 失败（returncode={proc.returncode}）", file=sys.stderr)
        for line in tail:
            print(f"  {line}", file=sys.stderr)
        return False

    summary = [line for line in proc.stdout.splitlines() if "强势候选" in line]
    print(f"[harvest] {stamp} 完成 · {' '.join(summary) or '已落盘'}")
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harvest-history", description="按天补 data/history/ 的缺口"
    )
    parser.add_argument("--days", type=int, default=21, help="往回看多少天，默认 21")
    parser.add_argument("--limit", type=int, default=1, help="这次最多补几格，默认 1")
    parser.add_argument("--max-attempts", type=int, default=3,
                        help="同一格连续失败多少次后放弃，默认 3")
    parser.add_argument("--timeout", type=int, default=600, help="单格超时秒数")
    parser.add_argument("--dry-run", action="store_true", help="只列出缺口，不跑")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    state = load_state()
    failures: dict[str, int] = state.setdefault("failures", {})

    slots = missing_slots(args.days)
    blocked = [s for s in slots if failures.get(s.date().isoformat(), 0) >= args.max_attempts]
    runnable = [s for s in slots if s not in blocked]

    print(
        f"[harvest] 窗口 {args.days} 天 · 已覆盖 {len(covered_dates())} 天 · "
        f"缺口 {len(slots)} 天 · 放弃 {len(blocked)} 天"
    )
    for slot in slots:
        mark = "（已放弃）" if slot in blocked else ""
        print(f"  {slot.date().isoformat()} {SLOT_HOUR_UTC:02d}:00Z{mark}")

    if args.dry_run or not runnable:
        if not runnable and slots:
            print("[harvest] 缺口全都标记成放弃了，检查 .harvest_state.json")
        return 0

    done = 0
    for slot in runnable[: args.limit]:
        key = slot.date().isoformat()
        if run_slot(slot, args.timeout):
            failures.pop(key, None)
            done += 1
        else:
            failures[key] = failures.get(key, 0) + 1
            print(f"[harvest] {key} 失败计数 {failures[key]}/{args.max_attempts}", file=sys.stderr)

    save_state(state)
    remaining = len(runnable) - done
    print(f"[harvest] 本次补 {done} 格，剩余 {remaining} 格")
    return 0 if done or not runnable else 1


if __name__ == "__main__":
    raise SystemExit(main())
