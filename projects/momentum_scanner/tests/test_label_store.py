"""标签落盘的离线测试：临时目录里跑，不碰真实 data/。"""

import json
import tempfile
import unittest
from pathlib import Path

from projects.momentum_scanner.services.label_service import LabelRecord
from projects.momentum_scanner.store import labels as label_store


def record(snapshot: str = "2026-10-08T041624Z", symbol: str = "METUSDT", **labels) -> LabelRecord:
    return LabelRecord(
        snapshot=snapshot,
        symbol=symbol,
        tier="强势候选",
        entry_price=0.469,
        model="jev-1.13.0",
        labeled_utc="2026-10-09T17:22:57+00:00",
        labels=labels or {"p_exhaustion": 0.17},
        usage={"input_tokens": 1808, "output_tokens": 132},
    )


class RoundTripTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_missing_file_reads_as_empty(self):
        self.assertEqual(label_store.load(self.dir), {})

    def test_append_then_load(self):
        label_store.append(record(), self.dir)

        loaded = label_store.load(self.dir)

        self.assertEqual(list(loaded), ["2026-10-08T041624Z:METUSDT"])
        self.assertEqual(loaded["2026-10-08T041624Z:METUSDT"].labels, {"p_exhaustion": 0.17})

    def test_append_is_append_only(self):
        label_store.append(record(), self.dir)
        label_store.append(record(symbol="GTCUSDT"), self.dir)

        lines = label_store.label_path(self.dir).read_text(encoding="utf-8").splitlines()

        self.assertEqual(len(lines), 2)

    def test_last_record_wins_so_labels_can_be_redone(self):
        """重打标签 = 往后面追加一条。读回来时后面的赢，历史行不动。"""
        label_store.append(record(p_exhaustion=0.9), self.dir)
        label_store.append(record(p_exhaustion=0.1), self.dir)

        loaded = label_store.load(self.dir)

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded["2026-10-08T041624Z:METUSDT"].labels["p_exhaustion"], 0.1)

    def test_a_half_written_line_does_not_kill_the_batch(self):
        """上次被 Ctrl-C 掉可能留下半截行；它不该让整批标签全部读不出来。"""
        label_store.append(record(), self.dir)
        path = label_store.label_path(self.dir)
        with path.open("a", encoding="utf-8") as handle:
            handle.write('{"snapshot": "2026-10-09T08')

        loaded = label_store.load(self.dir)

        self.assertEqual(len(loaded), 1)

    def test_json_lines_are_readable_and_not_ascii_escaped(self):
        label_store.append(record(), self.dir)

        text = label_store.label_path(self.dir).read_text(encoding="utf-8")

        self.assertIn("强势候选", text)
        self.assertEqual(json.loads(text.splitlines()[0])["symbol"], "METUSDT")


class BySnapshotTest(unittest.TestCase):
    def test_grouping(self):
        records = {
            record().key: record(),
            record(symbol="GTCUSDT").key: record(symbol="GTCUSDT"),
            record(snapshot="2026-10-09T082419Z").key: record(snapshot="2026-10-09T082419Z"),
        }

        grouped = label_store.by_snapshot(records)

        self.assertEqual(sorted(grouped), ["2026-10-08T041624Z", "2026-10-09T082419Z"])
        self.assertEqual(sorted(grouped["2026-10-08T041624Z"]), ["GTCUSDT", "METUSDT"])
        self.assertEqual(grouped["2026-10-09T082419Z"]["METUSDT"], {"p_exhaustion": 0.17})


if __name__ == "__main__":
    unittest.main()
