"""补历史快照的采集脚本：缺口识别与「连续失败就放弃」的退避。"""

from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

from projects.momentum_scanner import harvest_history as hh


class HistoryDirMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self._saved = (hh.HISTORY_DIR, hh.STATE_FILE)
        hh.HISTORY_DIR = self.dir
        hh.STATE_FILE = self.dir / ".harvest_state.json"

    def tearDown(self):
        hh.HISTORY_DIR, hh.STATE_FILE = self._saved
        self._tmp.cleanup()

    def write_snapshot(self, name: str, end_utc: str | None) -> None:
        payload = {} if end_utc is None else {"end_utc": end_utc}
        (self.dir / name).write_text(json.dumps(payload), encoding="utf-8")


class CoveredDatesTest(HistoryDirMixin, unittest.TestCase):
    def test_reads_end_utc_from_every_snapshot(self):
        self.write_snapshot("a.json", "2026-10-02T09:00:00+00:00")
        self.write_snapshot("b.json", "2026-09-30T09:00:00+00:00")
        self.write_snapshot("c.json", "2026-10-02T14:00:00Z")
        self.assertEqual(hh.covered_dates(), {"2026-10-02", "2026-09-30"})

    def test_skips_snapshots_without_end_utc(self):
        self.write_snapshot("old.json", None)
        self.assertEqual(hh.covered_dates(), set())

    def test_skips_broken_json(self):
        (self.dir / "broken.json").write_text("{not json", encoding="utf-8")
        self.write_snapshot("ok.json", "2026-10-01T12:00:00+00:00")
        self.assertEqual(hh.covered_dates(), {"2026-10-01"})


class MissingSlotsTest(HistoryDirMixin, unittest.TestCase):
    def test_only_returns_gaps_and_never_today(self):
        now = datetime(2026, 10, 6, 20, 0, tzinfo=timezone.utc)
        self.write_snapshot("a.json", "2026-10-04T09:00:00+00:00")
        self.write_snapshot("b.json", "2026-10-05T09:00:00+00:00")
        slots = hh.missing_slots(3, now=now)
        # 窗口是 10-03 / 10-04 / 10-05，今天 10-06 不在窗口里
        self.assertEqual([s.date().isoformat() for s in slots], ["2026-10-03"])

    def test_slots_use_the_configured_hour(self):
        now = datetime(2026, 10, 6, 20, 0, tzinfo=timezone.utc)
        slots = hh.missing_slots(2, now=now)
        self.assertEqual([s.hour for s in slots], [hh.SLOT_HOUR_UTC, hh.SLOT_HOUR_UTC])
        self.assertEqual([s.tzinfo for s in slots], [timezone.utc, timezone.utc])

    def test_empty_when_everything_covered(self):
        now = datetime(2026, 10, 6, 20, 0, tzinfo=timezone.utc)
        self.write_snapshot("a.json", "2026-10-05T09:00:00+00:00")
        self.assertEqual(hh.missing_slots(1, now=now), [])


class AttemptLedgerTest(HistoryDirMixin, unittest.TestCase):
    def test_gives_up_after_max_attempts(self):
        """一个永远补不上的日期不能把后面的日期全堵住。"""
        # 固定时钟：否则这个用例的结果会随运行日期漂移
        self._saved_now = hh.now_utc
        hh.now_utc = lambda: datetime(2026, 10, 6, 20, 0, tzinfo=timezone.utc)
        self.addCleanup(setattr, hh, "now_utc", self._saved_now)
        hh.STATE_FILE.write_text(
            json.dumps({"failures": {"2026-10-05": 3}}), encoding="utf-8"
        )
        stdout = StringIO()
        with redirect_stdout(stdout):
            rc = hh.main(["--days", "1", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("已放弃", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
