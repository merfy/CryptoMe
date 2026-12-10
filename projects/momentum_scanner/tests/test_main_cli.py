"""main.py 的 stdout 契约：`--json` 时必须是一个干净的 JSON 文档。

2026-10-09 踩到的坑：给 `qq_brief.py` 加上 `--out` 之后，main.py 在 JSON 后面又打了
一行「另存为 …」，而 qq_brief 是直接 `json.loads(proc.stdout)` 的，于是
`JSONDecodeError: Extra data` —— 扫描明明跑完了，简报却发不出去。
这些用例不起网络：ScanService 被替换掉，只验证参数解析到输出的这一段。
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from projects.momentum_scanner import main as main_cli
from projects.momentum_scanner.tests.helpers import make_candidate, make_result


class JsonModeStdoutTest(unittest.TestCase):
    def _run(self, argv: list[str]) -> tuple[int, str]:
        result = make_result(candidates=[make_candidate("AAAUSDT")])
        with mock.patch.object(main_cli, "ScanService") as service:
            service.return_value.run.return_value = result
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                code = main_cli.main(argv)
        return code, captured.getvalue()

    def test_json_with_out_keeps_stdout_parseable(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "latest_scan.json"

            code, out = self._run(["--json", "--out", str(target)])

            self.assertEqual(code, 0)
            # 这里抛 ValueError 就说明 stdout 里掺了 JSON 以外的东西。
            payload = json.loads(out)
            self.assertEqual(len(payload["candidates"]), 1)
            # --out 写的和 stdout 给的必须是同一份结果。
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8")), payload
            )

    def test_json_alone_keeps_stdout_parseable(self):
        code, out = self._run(["--json"])

        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)["candidates"]), 1)


class FailedScanTest(unittest.TestCase):
    """扫描没取到数据时：退出码非 0，且**不写** `--out`（第 45 节）。

    `--out` 指向的是看板读的 `latest_scan.json`。2026-10-11 14:37 那轮 Binance 全量
    HTTP 451、`full_computed=0`，照样被写进去，看板于是显示成「强势 0 / 观察 0」——
    一次失败的扫描被读成了「行情转冷」。
    """

    def _run(self, argv: list[str], result):
        with mock.patch.object(main_cli, "ScanService") as service:
            service.return_value.run.return_value = result
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                code = main_cli.main(argv)
        return code, captured.getvalue()

    def test_a_scan_that_computed_nothing_exits_nonzero_and_keeps_the_file(self):
        failed = make_result([], full_computed=0, errors={"BTCUSDT": "HTTP 451 refused"})
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "latest_scan.json"
            target.write_text("上一轮的好数据", encoding="utf-8")

            code, out = self._run(["--json", "--out", str(target)], failed)

            self.assertEqual(code, 1)
            self.assertEqual(out, "")  # stdout 是干净的：qq_brief 靠退出码判断
            self.assertEqual(target.read_text(encoding="utf-8"), "上一轮的好数据")

    def test_a_quiet_market_still_writes(self):
        """真的一个候选都没有（`full_computed=0`）但没报错——照常写。"""
        quiet = make_result([], full_computed=0)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "latest_scan.json"

            code, _out = self._run(["--json", "--out", str(target)], quiet)

            self.assertEqual(code, 0)
            self.assertTrue(target.exists())


if __name__ == "__main__":
    unittest.main()
