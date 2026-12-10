"""QQ 简报推送脚本：排版、截断与凭据选择（全部离线）。"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from projects.momentum_scanner import qq_brief as qb


def candidate(symbol: str, tier: str | None, **extra) -> dict:
    data = {
        "symbol": symbol,
        "name": f"{symbol} 全名",
        "tier": tier,
        "change_24h_pct": 12.5,
        "rvol50": 4.2,
        "price": 0.4321,
        "market_cap_usd": 123_000_000.0,
        "quote_volume_24h_usd": 45_000_000.0,
        "rel_strength_pp": 13.8,
        "veto": [],
    }
    data.update(extra)
    return data


def snapshot(candidates: list[dict], **counts) -> dict:
    base = {"scanned": 495, "data_issue": 0, "excluded_tokenized": 0}
    base.update(counts)
    return {
        "end_utc": "2026-10-08T09:00:00Z",
        "btc_change_24h_pct": -1.29,
        "counts": base,
        "candidates": candidates,
    }


def ta_snapshot(symbol: str, *, state: str = "上升", triggered: bool = False,
                stop_distance_pct: float | None = -5.42) -> dict:
    return {
        "symbol": symbol,
        "as_of_ms": 1_760_000_000_000,
        "regime": {"state": state},
        "signal": {"triggered": triggered, "stop_distance_pct": stop_distance_pct},
    }


class BuildBriefingTest(unittest.TestCase):
    def test_groups_by_tier(self):
        msg = qb.build_briefing(
            snapshot(
                [
                    candidate("AAAAUSDT", "强势候选"),
                    candidate("BBBBUSDT", "观察候选"),
                    candidate("CCCCUSDT", None),
                ]
            )
        )
        self.assertIn("🟢 强势候选 1 条", msg)
        self.assertIn("🟡 观察候选 1 条", msg)
        self.assertIn("AAAAUSDT", msg)
        self.assertIn("BBBBUSDT", msg)
        self.assertNotIn("CCCCUSDT", msg)  # 未入选的不进简报
        self.assertIn("扫描：495 个交易对", msg)
        self.assertIn("BTC 24h：-1.29%", msg)

    def test_empty_candidates(self):
        msg = qb.build_briefing(snapshot([]))
        self.assertIn("🟢 强势候选 0 条\n（无）", msg)
        self.assertIn("🟡 观察候选 0 条\n（无）", msg)

    def test_price_uses_the_dashboard_formatter(self):
        """现价沿用 services/formatting.format_price：量级从 0.0000007 到 80000，
        两边各写一套就会对不上。"""
        msg = qb.build_briefing(
            snapshot(
                [
                    candidate("AAAAUSDT", "强势候选", price=0.4321),
                    candidate("BBBBUSDT", "观察候选", price=42500.5),
                ]
            )
        )

        self.assertIn("现价 0.43210", msg)
        self.assertIn("现价 42,500.50", msg)

    def test_price_missing_shows_placeholder(self):
        msg = qb.build_briefing(snapshot([candidate("AAAAUSDT", "强势候选", price=None)]))
        self.assertIn("现价 -", msg)

    def test_blocked_veto_is_listed(self):
        msg = qb.build_briefing(
            snapshot(
                [
                    candidate(
                        "AAAAUSDT",
                        "强势候选",
                        veto=[
                            {"code": "VETO_LEVERAGE", "status": "blocked", "detail": "OI 异常"},
                            {"code": "VETO_UNLOCK", "status": "unknown", "detail": "缺数据"},
                        ],
                    )
                ]
            )
        )
        self.assertIn("⚠ 一票否决：VETO_LEVERAGE", msg)
        self.assertNotIn("VETO_UNLOCK", msg)  # unknown 不是命中

    def test_notes_line_only_when_needed(self):
        self.assertNotIn("📋", qb.build_briefing(snapshot([])))
        msg = qb.build_briefing(snapshot([], data_issue=2, excluded_tokenized=87))
        self.assertIn("数据异常/映射未知 2", msg)
        self.assertIn("剔除代币化资产 87", msg)

    def test_long_message_is_cut_on_line_boundaries(self):
        data = snapshot([candidate(f"COIN{i:02d}USDT", "强势候选") for i in range(120)])
        msg = qb.build_briefing(data)
        self.assertLessEqual(len(msg), qb.MAX_LEN)
        self.assertTrue(msg.startswith("━━━ 加密动量扫描 · 简报 ━━━"))
        saved = qb.MAX_LEN
        qb.MAX_LEN = 10**6  # 关掉裁剪，拿同一份数据的完整排版做对照
        try:
            full_lines = qb.build_briefing(data).splitlines()
        finally:
            qb.MAX_LEN = saved
        self.assertGreater(len(full_lines), len(msg.splitlines()))  # 确实裁掉了尾巴
        for line in msg.splitlines():
            self.assertIn(line, full_lines)  # 没有半行


class TaSectionTest(unittest.TestCase):
    """简报末尾的「单币技术面」段落（docs/03 §1.3）。"""

    def test_renders_reading_per_candidate(self):
        data = snapshot([candidate("AAAAUSDT", "强势候选"), candidate("BBBBUSDT", "观察候选")])
        index = {
            "AAAAUSDT": ta_snapshot("AAAAUSDT", state="上升", triggered=True, stop_distance_pct=-5.42),
            "BBBBUSDT": ta_snapshot("BBBBUSDT", state="筑底"),
        }
        msg = qb.build_briefing(data, index)
        self.assertIn("📊 单币技术面", msg)
        self.assertIn("AAAAUSDT 上升 · 已触发 · 止损 5.42%", msg)
        self.assertIn("BBBBUSDT 筑底 · 未触发 · 止损 5.42%", msg)
        self.assertIn(qb.TA_RESEARCH_NOTE, msg)
        # 未入选的币不进简报，所以也不进 TA 段
        slack = {**index, "ZZZZUSDT": ta_snapshot("ZZZZUSDT")}
        self.assertNotIn("ZZZZUSDT", qb.build_briefing(data, slack))

    def test_no_snapshot_means_no_section(self):
        data = snapshot([candidate("AAAAUSDT", "强势候选")])
        msg = qb.build_briefing(data, {"OTHERUSDT": ta_snapshot("OTHERUSDT")})
        self.assertNotIn("📊 单币技术面", msg)
        self.assertNotIn("OTHERUSDT", msg)

    def test_section_survives_truncation_of_a_long_candidate_list(self):
        cands = [candidate(f"COIN{i:02d}USDT", "强势候选", name="X" * 60) for i in range(120)]
        index = {"COIN119USDT": ta_snapshot("COIN119USDT")}
        msg = qb.build_briefing(snapshot(cands), index)
        self.assertLessEqual(len(msg), qb.MAX_LEN)
        # TA 段在最后，且候选长尾被裁掉后它仍在
        self.assertIn("📊 单币技术面", msg)
        self.assertIn("COIN119USDT 上升 · 未触发 · 止损 5.42%", msg)

    def test_read_ta_index_tolerates_broken_store(self):
        with mock.patch.object(qb, "load_ta_signals", side_effect=RuntimeError("boom")):
            self.assertEqual(qb.read_ta_index(), {})


class LoadAppSecretTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._saved = qb.CREDENTIALS
        qb.CREDENTIALS = Path(self._tmp.name) / ".credentials.yaml"

    def tearDown(self):
        qb.CREDENTIALS = self._saved
        self._tmp.cleanup()

    def write(self, text: str) -> None:
        qb.CREDENTIALS.write_text(text, encoding="utf-8")

    def test_im_connect_wins_over_qqbot_secret(self):
        self.write(
            "DSH_QQBOT_APP_SECRET_ABC: wrong-one\n"
            "im_connect_qq_45500be2d5fd_appSecret: right-one\n"
        )
        self.assertEqual(qb.load_app_secret(), "right-one")

    def test_explicit_secret_ref_wins_over_im_connect(self):
        self.write(
            "DSH_QQBOT_APP_SECRET_TARGET: configured-one\n"
            "im_connect_qq_45500be2d5fd_appSecret: other-bot\n"
        )
        self.assertEqual(qb.load_app_secret("DSH_QQBOT_APP_SECRET_TARGET"), "configured-one")

    def test_unknown_secret_ref_does_not_fall_back_to_another_bot(self):
        self.write("im_connect_qq_45500be2d5fd_appSecret: other-bot\n")
        with self.assertRaises(RuntimeError):
            qb.load_app_secret("DSH_QQBOT_APP_SECRET_MISSING")

    def test_falls_back_to_any_qq_secret(self):
        self.write("DSH_QQBOT_APP_SECRET_ABC: only-one\n")
        self.assertEqual(qb.load_app_secret(), "only-one")

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            qb.load_app_secret()

    def test_secret_not_present_raises(self):
        self.write("openai: sk-xxx\n")
        with self.assertRaises(RuntimeError):
            qb.load_app_secret()


class BotConfigTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._saved = qb.QQ_CONFIG
        qb.QQ_CONFIG = Path(self._tmp.name) / "config.json"

    def tearDown(self):
        qb.QQ_CONFIG = self._saved
        self._tmp.cleanup()

    def test_returns_the_secret_reference_for_the_selected_bot(self):
        qb.QQ_CONFIG.write_text(
            json.dumps(
                {
                    "bots": [
                        {
                            "appId": "app-id",
                            "ownerUserOpenid": "owner-openid",
                            "secretRef": "DSH_QQBOT_APP_SECRET_TARGET",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(
            qb.get_bot_config(),
            {
                "app_id": "app-id",
                "openid": "owner-openid",
                "secret_ref": "DSH_QQBOT_APP_SECRET_TARGET",
            },
        )


if __name__ == "__main__":
    unittest.main()


class ScanCommandTest(unittest.TestCase):
    """每日那次扫描要顺手更新看板默认读的快照。

    不写的话，前端永远看不到这个任务扫出来的结果——看板读的是
    ``data/latest_scan.json``，而它以前只由手动扫描写。
    """

    def setUp(self):
        self._saved = qb.LATEST_SCAN
        qb.LATEST_SCAN = Path("/tmp/qq-brief-test-latest.json")

    def tearDown(self):
        qb.LATEST_SCAN = self._saved

    def test_scan_passes_json_and_out(self):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = list(cmd)
            captured["kwargs"] = kwargs
            payload = {"counts": {"scanned": 1}, "candidates": [], "btc_change_24h_pct": 0.0}
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

        with mock.patch.object(qb.subprocess, "run", fake_run):
            code = qb.main(["--dry-run"])

        self.assertEqual(code, 0)
        cmd = captured["cmd"]
        self.assertIn("--json", cmd)
        self.assertIn("--out", cmd)
        self.assertIn(str(qb.LATEST_SCAN), cmd)
        self.assertNotIn("--end-time", cmd)  # 实时扫描，不是历史回放
        self.assertEqual(captured["kwargs"]["timeout"], qb.SCAN_TIMEOUT)

    def test_scan_gives_up_after_all_retries(self):
        """第 56 节：扫描失败会在 30s 后重试，最多 `SCAN_RETRIES` 次才认输。"""
        calls: list[int] = []

        def fake_run(cmd, **kwargs):
            calls.append(1)
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

        with mock.patch.object(qb.subprocess, "run", fake_run),              mock.patch.object(qb.time, "sleep"):
            self.assertEqual(qb.main(["--dry-run"]), 1)

        self.assertEqual(len(calls), qb.SCAN_RETRIES + 1)

    def test_scan_failure_pushes_a_qq_notice(self):
        """失败也要吱一声，不能只进日志（第 46 节）。"""
        sent: list[str] = []

        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

        def fake_send(_app_id, _secret, _openid, content):
            sent.append(content)
            return "msg-1"

        def fake_config():
            return {"app_id": "a", "openid": "o", "secret_ref": "ref"}

        with mock.patch.object(qb.subprocess, "run", fake_run),              mock.patch.object(qb.time, "sleep"),              mock.patch.object(qb, "get_bot_config", fake_config),              mock.patch.object(qb, "load_app_secret", lambda _ref=None: "s"),              mock.patch.object(qb, "send_qq_message", fake_send):
            code = qb.main([])

        self.assertEqual(code, 1)
        self.assertEqual(len(sent), 1)
        self.assertIn("扫描失败", sent[0])
        self.assertIn("boom", sent[0])

    def test_scan_retries_a_transient_failure_then_succeeds(self):
        """451 这类瞬时失败重试一次就通（docs 49.3 实测过第二次成功）。"""
        runs: list[int] = []

        def fake_run(cmd, **kwargs):
            runs.append(1)
            if len(runs) == 1:
                return subprocess.CompletedProcess(
                    cmd, 1, stdout="", stderr="HTTP 451 for api.binance.com"
                )
            payload = {
                "counts": {"scanned": 1},
                "candidates": [],
                "btc_change_24h_pct": 0.0,
            }
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

        with mock.patch.object(qb.subprocess, "run", fake_run),              mock.patch.object(qb.time, "sleep") as sleep:
            code = qb.main(["--dry-run"])

        self.assertEqual(code, 0)
        self.assertEqual(len(runs), 2)
        sleep.assert_called_once_with(qb.RETRY_BACKOFF_SECONDS)

    def _run_full_push(self, fake_run, sent, argv=None):
        def fake_config():
            return {"app_id": "a", "openid": "o", "secret_ref": "ref"}

        def fake_send(_app_id, _secret, _openid, content):
            sent.append(content)
            return "msg-1"

        with mock.patch.object(qb.subprocess, "run", fake_run),              mock.patch.object(qb, "get_bot_config", fake_config),              mock.patch.object(qb, "load_app_secret", lambda _ref=None: "s"),              mock.patch.object(qb, "send_qq_message", fake_send):
            return qb.main(argv or [])

    def _scan_ok(self, cmd, **kwargs):
        payload = {
            "counts": {"scanned": 1},
            "candidates": [candidate("AAAAUSDT", "强势候选")],
            "btc_change_24h_pct": 0.0,
        }
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    def _with_ta_store(self):
        """把单币快照目录指到临时目录，让批量分析「写下的」快照可被简报读回。"""
        tmp = tempfile.TemporaryDirectory()
        base = Path(tmp.name)
        snapshot_dir = base / "AAAAUSDT"
        snapshot_dir.mkdir()
        (snapshot_dir / "2026-10-08T090000Z.json").write_text(
            json.dumps(ta_snapshot("AAAAUSDT", state="上升", triggered=True)), encoding="utf-8"
        )
        return tmp, base

    def test_runs_the_single_coin_batch_before_pushing(self):
        """先补单币技术面快照，再把它排进同一条简报推出去（docs/03 §1.3）。"""
        cmds: list[list[str]] = []
        sent: list[str] = []
        tmp, base = self._with_ta_store()

        def fake_run(cmd, **kwargs):
            cmds.append(list(cmd))
            return self._scan_ok(cmd, **kwargs)

        try:
            with mock.patch.object(qb, "SIGNALS_DIR", base):
                self.assertEqual(self._run_full_push(fake_run, sent, ["--include-ta"]), 0)
        finally:
            tmp.cleanup()

        ta = [cmd for cmd in cmds if "analyze-scan" in cmd]
        self.assertEqual(len(ta), 1)
        self.assertIn("--save", ta[0])
        self.assertEqual(len(sent), 1)
        self.assertIn("📊 单币技术面", sent[0])
        self.assertIn("AAAAUSDT 上升 · 已触发 · 止损 5.42%", sent[0])

    def test_default_push_skips_failed_ta_section(self):
        cmds: list[list[str]] = []
        sent: list[str] = []

        def fake_run(cmd, **kwargs):
            cmds.append(list(cmd))
            return self._scan_ok(cmd, **kwargs)

        self.assertEqual(self._run_full_push(fake_run, sent), 0)
        self.assertEqual([cmd for cmd in cmds if "analyze-scan" in cmd], [])
        self.assertNotIn("📊 单币技术面", sent[0])

    def test_ta_batch_failure_does_not_change_the_push_result(self):
        """TA 只是研究参考：它挂了也不能把已经推出去的简报说成失败。"""
        sent: list[str] = []

        def fake_run(cmd, **kwargs):
            if "analyze-scan" in cmd:
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")
            return self._scan_ok(cmd, **kwargs)

        with mock.patch.object(qb, "load_ta_signals", side_effect=RuntimeError("boom")):
            self.assertEqual(self._run_full_push(fake_run, sent, ["--include-ta"]), 0)
        self.assertEqual(len(sent), 1)
        self.assertNotIn("📊 单币技术面", sent[0])  # TA 段整个不出现

    def test_dry_run_does_not_write_ta_snapshots(self):
        cmds: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            cmds.append(list(cmd))
            return self._scan_ok(cmd, **kwargs)

        with mock.patch.object(qb.subprocess, "run", fake_run),              mock.patch.object(qb, "read_ta_index", lambda: {}):
            self.assertEqual(qb.main(["--dry-run"]), 0)

        self.assertEqual([cmd for cmd in cmds if "analyze-scan" in cmd], [])


class FakeQQResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self):
        return self._body


class MsgSeqTest(unittest.TestCase):
    """`msg_seq` 必须落在 QQ 要求的 1~65535 里。

    2026-10-09 的修复口径（来自 DSH 侧 `news-digest/scripts/send_digest.mjs`）：
    这个字段以前用 `int(time.time())`（十位数），而 `Date.now() ^ rand` 那种写法
    更会被截成 32 位有符号整数变成负数，两种都会被 QQ 以 `40011000` 拒绝。
    """

    def test_seq_stays_in_the_legal_range(self):
        # 多取样几次：随机数写法一旦把区间算错，越界很容易在这里露出来。
        for _ in range(500):
            seq = qb.next_msg_seq()
            self.assertIsInstance(seq, int)
            self.assertGreaterEqual(seq, 1)
            self.assertLessEqual(seq, qb.MSG_SEQ_MAX)

    def test_send_uses_a_legal_seq(self):
        seen = {}

        def fake_urlopen(request, timeout=None):
            if request.full_url.endswith("/getAppAccessToken"):
                return FakeQQResponse({"access_token": "tok"})
            seen["body"] = json.loads(request.data.decode("utf-8"))
            return FakeQQResponse({"id": "MSGID-1"})

        with mock.patch.object(qb.urllib.request, "urlopen", fake_urlopen):
            msg_id = qb.send_qq_message("123", "secret", "OPENID", "你好")

        self.assertEqual(msg_id, "MSGID-1")
        self.assertEqual(seen["body"]["msg_type"], 0)
        self.assertEqual(seen["body"]["content"], "你好")
        self.assertGreaterEqual(seen["body"]["msg_seq"], 1)
        self.assertLessEqual(seen["body"]["msg_seq"], qb.MSG_SEQ_MAX)


class ArchiveDailyHistoryTest(unittest.TestCase):
    """每日扫描结果按 UTC 日期幂等归档进 history/。"""

    def test_archive_once_per_utc_date(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            latest = base / "latest_scan.json"
            hdir = base / "history"
            latest.write_text(
                json.dumps(
                    {
                        "scanned_symbols": 120,
                        "end_utc": "2026-12-07T00:00:00+00:00",
                        "scan_started_utc": "2026-12-07T00:00:05+00:00",
                    }
                ),
                encoding="utf-8",
            )

            first = qb.archive_daily_history(latest_path=latest, history_dir=hdir)
            self.assertIsNotNone(first)
            self.assertTrue(first.is_file())
            self.assertEqual(first.name, "2026-12-07T000000Z.json")

            second = qb.archive_daily_history(latest_path=latest, history_dir=hdir)
            self.assertIsNone(second)
            self.assertEqual(len(list(hdir.glob("*.json"))), 1)
