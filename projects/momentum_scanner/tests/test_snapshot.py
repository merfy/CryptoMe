import json
import tempfile
import unittest
from pathlib import Path

from projects.momentum_scanner.services.veto_service import STATUS_TRIGGERED, STATUS_UNKNOWN, VetoHit
from projects.momentum_scanner.store import snapshot
from projects.momentum_scanner.tests.helpers import make_candidate, make_result


class RoundTripTest(unittest.TestCase):
    def setUp(self):
        self.candidate = make_candidate(
            veto=[
                VetoHit("VETO_DISTRIBUTION", STATUS_TRIGGERED, "命中 2 项：上影、假突破"),
                VetoHit("VETO_UNLOCK", STATUS_UNKNOWN, "缺少解锁日历数据"),
            ]
        )
        self.result = make_result([self.candidate])

    def test_payload_is_json_serializable(self):
        text = json.dumps(snapshot.result_to_dict(self.result), ensure_ascii=False)
        self.assertNotIn("Infinity", text)
        self.assertNotIn("NaN", text)

    def test_counts_summary(self):
        payload = snapshot.result_to_dict(self.result)
        self.assertEqual(
            payload["counts"],
            {
                "scanned": 491,
                "full_computed": 1,
                "prescreened_skipped": 481,
                "strong": 1,
                "watch": 0,
                "data_issue": 0,
                "excluded_tokenized": 0,
            },
        )

    def test_tokenized_exclusions_survive_the_round_trip(self):
        result = make_result([self.candidate], excluded_tokenized=["AAOIBUSDT", "MVLLBUSDT"])
        payload = snapshot.result_to_dict(result)

        self.assertEqual(payload["counts"]["excluded_tokenized"], 2)
        restored = snapshot.result_from_dict(json.loads(json.dumps(payload)))
        self.assertEqual(restored.excluded_tokenized, ["AAOIBUSDT", "MVLLBUSDT"])

    def test_no_candidate_field_is_silently_dropped(self):
        """Candidate 加字段时忘了同步 candidate_from_dict，数据就会静默消失。

        这个断言故意写成"遍历全部字段"，而不是逐个点名：发生过一次就够了——
        `oi_change_24h_pct` / `funding_8h_pct` / `oi_notional_usd` 就是这么丢的，
        磁盘上有值、读回来全是 None，回测拿着缺数据的子集照样出报告。
        """
        from dataclasses import fields

        original = make_candidate()
        original.oi_change_24h_pct = 271.6989004388586
        original.funding_8h_pct = -0.553342
        original.oi_notional_usd = 4_572_679.17

        restored = snapshot.candidate_from_dict(
            json.loads(json.dumps(snapshot.candidate_to_dict(original)))
        )

        for spec in fields(original):
            self.assertEqual(
                getattr(restored, spec.name),
                getattr(original, spec.name),
                f"{spec.name} 在读回时丢了或变了",
            )

    def test_round_trip_preserves_candidate(self):
        payload = snapshot.result_to_dict(self.result)
        restored = snapshot.result_from_dict(json.loads(json.dumps(payload)))

        self.assertEqual(restored.scanned_symbols, 491)
        self.assertEqual(restored.full_computed, 1)
        self.assertEqual(restored.btc_change_24h_pct, -0.97)

        candidate = restored.candidates[0]
        self.assertEqual(candidate.symbol, "HOTUSDT")
        self.assertEqual(candidate.name, "Hot Token")
        self.assertEqual(candidate.score, 5)
        self.assertEqual(candidate.tier, "强势候选")
        self.assertEqual(candidate.score_text, "5/5")
        self.assertEqual(candidate.veto_codes, ["VETO_DISTRIBUTION"])
        self.assertEqual(candidate.unknown_veto_codes, ["VETO_UNLOCK"])
        self.assertEqual(len(candidate.conditions), 5)
        self.assertTrue(candidate.conditions[0].passed)
        self.assertEqual(candidate.conditions[0].label, "24h涨幅")

    def test_scan_duration_survives_the_round_trip(self):
        """扫描用时（第 43 节才加的字段）：漏了它，界面上那行就永远显示占位符。"""
        payload = snapshot.result_to_dict(self.result)
        restored = snapshot.result_from_dict(json.loads(json.dumps(payload)))

        self.assertEqual(restored.duration_seconds, self.result.duration_seconds)

    def test_a_snapshot_without_a_duration_reads_back_as_none(self):
        """老快照没有这个键，读回来得是 None（界面显示占位符），不能抛 KeyError。"""
        payload = snapshot.result_to_dict(self.result)
        payload.pop("duration_seconds")

        self.assertIsNone(snapshot.result_from_dict(payload).duration_seconds)

    def test_round_trip_survives_double_encoding(self):
        payload = snapshot.result_to_dict(self.result)
        # 走一遍磁盘格式：json 文本 → 再解析
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        restored = snapshot.result_from_dict(json.loads(text))
        self.assertEqual(restored.candidates[0].score_text, "5/5")


class FileTest(unittest.TestCase):
    def test_write_and_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = make_result([make_candidate("AAAUSDT"), make_candidate("BBBUSDT", score=4)])
            path = snapshot.write_snapshot(result, Path(tmp))

            self.assertEqual(path, Path(tmp) / "latest_scan.json")
            self.assertTrue(path.is_file())
            self.assertEqual(len(snapshot.list_history(Path(tmp))), 1)

            restored = snapshot.read_snapshot(path)
            self.assertEqual(
                [c.symbol for c in restored.candidates], ["AAAUSDT", "BBBUSDT"]
            )

    def test_list_history_is_newest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "history"
            history.mkdir(parents=True)
            for name in ("2026-01-01T000000Z.json", "2026-03-01T000000Z.json", "2026-02-01T000000Z.json"):
                (history / name).write_text("{}", encoding="utf-8")

            names = [p.name for p in snapshot.list_history(Path(tmp))]
            self.assertEqual(
                names,
                [
                    "2026-03-01T000000Z.json",
                    "2026-02-01T000000Z.json",
                    "2026-01-01T000000Z.json",
                ],
            )

    def test_list_history_on_empty_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(snapshot.list_history(Path(tmp)), [])
            self.assertIsNone(snapshot.latest_snapshot(Path(tmp)))

    def test_candidate_with_no_conditions_round_trips(self):
        payload = snapshot.result_to_dict(make_result([make_candidate(conditions=[])]))
        restored = snapshot.result_from_dict(payload)
        self.assertEqual(restored.candidates[0].conditions, [])
        self.assertEqual(restored.candidates[0].score_text, "0/0")

    def test_write_latest_false_keeps_history_only(self):
        """历史回归不能覆盖 latest_scan.json，否则看板会把回归结果当成最新扫描。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            snapshot.write_snapshot(make_result([make_candidate("LIVEUSDT")]), base)

            returned = snapshot.write_snapshot(
                make_result([make_candidate("REGUSDT")]), base, write_latest=False
            )

            self.assertIsNone(returned)
            self.assertTrue(snapshot.list_history(base))
            latest = snapshot.read_snapshot(snapshot.latest_snapshot(base))
            self.assertEqual([c.symbol for c in latest.candidates], ["LIVEUSDT"])


if __name__ == "__main__":
    unittest.main()


class HarvestStateFileTest(unittest.TestCase):
    def test_list_history_ignores_non_snapshot_files(self):
        """`history/` 里还住着采集脚本的状态文件，它不是快照。

        `pathlib.glob` 连点开头的文件也一起匹配，不过滤的话 `.harvest_state.json`
        会当成一行假快照出现在历史表里，选中就读出一份空结果。
        """
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "history"
            history.mkdir()
            (history / "2026-10-08T041624Z.json").write_text("{}", encoding="utf-8")
            (history / ".harvest_state.json").write_text('{"failures": {}}', encoding="utf-8")

            names = [p.name for p in snapshot.list_history(Path(tmp))]

            self.assertEqual(names, ["2026-10-08T041624Z.json"])
