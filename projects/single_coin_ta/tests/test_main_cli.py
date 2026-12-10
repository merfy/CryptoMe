"""CLI 接线：参数解析、币池、以及四个子命令不改网络的冒烟测试。"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from projects.single_coin_ta import main
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.tests import helpers


class FakeClient:
    """只读本地面板的假客户端：CLI 的取数分支不该在单测里碰网络。"""

    def __init__(self, panel=None):
        self.panel = panel or {}
        self.data_dir = Path("/tmp/never-written")
        self.downloads = []

    def load(self, symbol, interval=settings.SINGLE_INTERVAL):
        return list(self.panel.get(symbol, []))

    def candles(self, symbol, interval=settings.SINGLE_INTERVAL, **kwargs):
        return list(self.panel.get(symbol, []))

    def download(self, symbol, interval=settings.SINGLE_INTERVAL, start=None, verbose=False):
        self.downloads.append((symbol, start))
        return self.data_dir / f"{symbol}.csv"


class ArgumentTest(unittest.TestCase):
    def test_parse_params_coerces_to_the_default_type(self):
        params = main.parse_params("ENTRY_DONCHIAN_BARS=55,EXIT_STOP_ATR_MULT=3.0")

        self.assertEqual(params["ENTRY_DONCHIAN_BARS"], 55)
        self.assertIsInstance(params["ENTRY_DONCHIAN_BARS"], int)
        self.assertAlmostEqual(params["EXIT_STOP_ATR_MULT"], 3.0)

    def test_unknown_param_is_rejected(self):
        with self.assertRaises(SystemExit):
            main.parse_params("NOT_A_PARAM=1")

    def test_symbol_list_defaults_to_the_documented_pool(self):
        self.assertEqual(main.symbol_list(None), list(settings.DEFAULT_SYMBOLS))
        self.assertEqual(main.symbol_list("btcusdt, ethusdt"), ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(main.symbol_list("BTCUSDT,USDCUSDT"), ["BTCUSDT"])

    def test_parser_defaults(self):
        args = main.build_parser().parse_args(["validate"])

        self.assertEqual(args.folds, settings.OOS_FOLDS)
        self.assertEqual(args.iterations, settings.CONTROL_PERMUTATIONS)
        self.assertFalse(args.no_save)

    def test_cell_text_names_the_grid_params(self):
        # 折表里只该出现网格在变的那四个参数，且用短名（早先按 "_" 切尾会都印成 BARS=）。
        text = main._cell_text(settings.resolve_params())

        self.assertIn("MA=210", text)
        self.assertIn("DC=20", text)
        self.assertIn("STOP=2", text)
        self.assertIn("TRAIL=3", text)
        self.assertNotIn("REGIME_MA_LONG_BARS", text)


class CommandSmokeTest(unittest.TestCase):
    def setUp(self):
        self.panel = {
            "AAAUSDT": helpers.ramp(400, start=100.0, step=1.0, spread=0.5),
            "BBBUSDT": helpers.ramp(400, start=50.0, step=0.4, spread=0.2),
        }

    def run_cli(self, argv, panel=None):
        out, err = io.StringIO(), io.StringIO()
        original = main.VisionKlineClient
        main.VisionKlineClient = lambda: FakeClient(self.panel if panel is None else panel)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = main.main(argv)
        finally:
            main.VisionKlineClient = original
        return code, out.getvalue(), err.getvalue()

    def test_analyze_json(self):
        code, out, _ = self.run_cli(["analyze", "AAAUSDT", "--json"])

        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["symbol"], "AAAUSDT")
        self.assertIn("state", payload["regime"])

    def test_analyze_text_lists_the_evidence(self):
        code, out, _ = self.run_cli(["analyze", "AAAUSDT"])

        self.assertEqual(code, 0)
        self.assertIn("阶段", out)
        self.assertIn("判定依据", out)

    def test_analyze_scan_reads_candidates_and_saves_each(self):
        """每日扫描任务的接口：读 latest_scan.json 的候选币，逐个落快照。"""
        with tempfile.TemporaryDirectory() as tmp:
            scan = Path(tmp) / "latest_scan.json"
            scan.write_text(
                json.dumps(
                    {
                        "candidates": [
                            {"symbol": "AAAUSDT"},
                            {"symbol": "BBBUSDT"},
                            {"symbol": "AAAUSDT"},  # 重复的只算一次
                            {"name": "没有 symbol 的行"},  # 跳过
                        ]
                    }
                ),
                encoding="utf-8",
            )
            written = []
            panel = dict(self.panel)
            panel["BTCUSDT"] = helpers.ramp(400, start=60_000.0, step=100.0, spread=50.0)
            original = main.signal_store.write_signal
            main.signal_store.write_signal = lambda signal, params=None: written.append(signal.symbol)
            try:
                code, out, _ = self.run_cli(
                    ["analyze-scan", "--scan", str(scan), "--save"], panel=panel
                )
            finally:
                main.signal_store.write_signal = original

        self.assertEqual(code, 0)
        self.assertIn("AAAUSDT", out)
        self.assertIn("BBBUSDT", out)
        # 候选两个 + 基准 BTCUSDT 一份。
        self.assertEqual(written, ["AAAUSDT", "BBBUSDT", "BTCUSDT"])

    def test_analyze_scan_needs_a_candidates_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            scan = Path(tmp) / "latest_scan.json"
            scan.write_text(json.dumps({"counts": {}}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                main.scan_candidate_symbols(scan)

    def test_analyze_scan_fails_when_every_symbol_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            scan = Path(tmp) / "latest_scan.json"
            scan.write_text(json.dumps({"candidates": [{"symbol": "AAAUSDT"}]}), encoding="utf-8")
            code, _, err = self.run_cli(["analyze-scan", "--scan", str(scan)], panel={})

        self.assertEqual(code, 1)
        self.assertIn("一个都没分析出来", err)

    def test_download_uses_the_requested_start(self):
        client = FakeClient(self.panel)
        args = main.build_parser().parse_args(["download", "--symbols", "AAAUSDT", "--start", "2020-01-01"])
        out = io.StringIO()
        with redirect_stdout(out):
            code = main.cmd_download(client, args)

        self.assertEqual(code, 0)
        self.assertEqual(client.downloads[0][0], "AAAUSDT")
        self.assertEqual(client.downloads[0][1].isoformat(), "2020-01-01")

    def test_replay_json(self):
        code, out, _ = self.run_cli(["replay", "--symbols", "AAAUSDT,BBBUSDT", "--json"])

        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["symbols"], ["AAAUSDT", "BBBUSDT"])
        self.assertEqual(payload["rule_version"], settings.RULE_VERSION)

    def test_replay_needs_data(self):
        code, _, err = self.run_cli(["replay", "AAAUSDT"], panel={})

        self.assertEqual(code, 1)
        self.assertIn("download", err)

    def test_validate_runs_end_to_end_and_saves_nothing(self):
        code, out, _ = self.run_cli(
            ["validate", "--symbols", "AAAUSDT,BBBUSDT", "--folds", "2", "--iterations", "5", "--no-save"]
        )

        self.assertIn(code, (0, 2))
        self.assertIn("合并测试集", out)
        self.assertIn("结论：", out)


class LoadPanelTest(unittest.TestCase):
    """取数分支：缓存存在就不联网，缺缓存才下载一次。"""

    def test_stale_cache_is_not_refetched(self):
        # helpers.ramp 的最后一根停在 2017 年，早于「昨天」——按老逻辑会被判成过期。
        client = FakeClient({"AAAUSDT": helpers.ramp(400)})

        panel = main.load_panel(client, ["AAAUSDT"], refresh=False, start=None, verbose=False)

        self.assertEqual(client.downloads, [])
        self.assertIn("AAAUSDT", panel)

    def test_missing_cache_triggers_one_download(self):
        client = FakeClient({})

        panel = main.load_panel(client, ["AAAUSDT"], refresh=False, start=None, verbose=False)

        self.assertEqual([symbol for symbol, _ in client.downloads], ["AAAUSDT"])
        self.assertEqual(panel, {})

    def test_refresh_forces_a_download(self):
        client = FakeClient({"AAAUSDT": helpers.ramp(400)})

        main.load_panel(client, ["AAAUSDT"], refresh=True, start=None, verbose=False)

        self.assertEqual([symbol for symbol, _ in client.downloads], ["AAAUSDT"])


if __name__ == "__main__":
    unittest.main()
