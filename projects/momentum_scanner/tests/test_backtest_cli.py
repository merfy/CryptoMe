"""backtest.py 里取数失败的处理：不能悄悄少算样本。"""

import unittest

from projects.momentum_scanner import backtest


class RaisingClient:
    def __init__(self, error):
        self.error = error
        self.calls = 0

    def klines_history(self, symbol, interval, end_time_ms, total, page_limit=None):
        self.calls += 1
        raise self.error


class FetcherTest(unittest.TestCase):
    def test_failure_is_recorded_and_reported_as_empty(self):
        failures = []
        client = RaisingClient(RuntimeError("HTTP 451 地域限制"))

        fetch = backtest.make_fetcher(client, 24, failures)

        self.assertEqual(fetch("AAAUSDT", 1_700_000_000_000), [])
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][0], "AAAUSDT")
        self.assertIn("451", failures[0][1])

    def test_same_symbol_only_fetched_and_recorded_once(self):
        failures = []
        client = RaisingClient(RuntimeError("boom"))

        fetch = backtest.make_fetcher(client, 24, failures)
        fetch("AAAUSDT", 1)
        fetch("AAAUSDT", 1)

        self.assertEqual(len(failures), 1)
        self.assertEqual(client.calls, 1)

    def test_failures_counter_is_optional(self):
        fetch = backtest.make_fetcher(RaisingClient(RuntimeError("boom")), 24)

        self.assertEqual(fetch("AAAUSDT", 1), [])

    def test_different_entry_times_are_cached_separately(self):
        failures = []
        client = RaisingClient(RuntimeError("boom"))

        fetch = backtest.make_fetcher(client, 24, failures)
        fetch("AAAUSDT", 1)
        fetch("AAAUSDT", 2)

        self.assertEqual(len(failures), 2)
        self.assertEqual(client.calls, 2)


if __name__ == "__main__":
    unittest.main()
