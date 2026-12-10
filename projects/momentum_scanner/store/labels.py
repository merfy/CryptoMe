"""TypeSafe 标签的落盘与读回（docs 36）。

存成 append-only 的 JSONL：一行一条，一行坏了不影响其余行，追加写也不必先把
整个文件读进内存重写。读回时同一个 (快照, 交易对) 后面的赢——重打标签就是
往后面追加一条，不需要改历史行。

和快照分开放在 ``labels/`` 子目录：快照是扫描的产物、标签是离线语料的产物，
混在一个目录里会让 ``list_history`` 那类「扫描目录」的逻辑要多长一堆过滤。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from projects.momentum_scanner.services.label_service import LabelRecord

from crypto_core.paths import SCANNER_DATA_DIR

DEFAULT_DATA_DIR = SCANNER_DATA_DIR
LABEL_FILE = "labels/labels.jsonl"


def label_path(data_dir: Path | str | None = None) -> Path:
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    return base / LABEL_FILE


def load(data_dir: Path | str | None = None) -> dict[str, LabelRecord]:
    """全部标签，按 ``LabelRecord.key`` 索引。"""
    path = label_path(data_dir)
    records: dict[str, LabelRecord] = {}
    if not path.is_file():
        return records
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = LabelRecord.from_dict(json.loads(line))
        except (ValueError, KeyError, TypeError):
            continue  # 半截行（上次被 Ctrl-C 掉）不该让整批重跑报废
        records[record.key] = record
    return records


def append(record: LabelRecord, data_dir: Path | str | None = None) -> Path:
    path = label_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")
        handle.flush()
    return path


def by_snapshot(records: Mapping[str, LabelRecord]) -> dict[str, dict[str, Any]]:
    """翻成 ``{快照名: {交易对: 标签}}``——回测按快照逐份对账时用这个。"""
    grouped: dict[str, dict[str, Any]] = {}
    for record in records.values():
        grouped.setdefault(record.snapshot, {})[record.symbol] = record.labels
    return grouped
