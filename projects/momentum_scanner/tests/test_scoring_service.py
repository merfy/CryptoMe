import unittest

from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services import scoring_service as ss

PASSING = {
    "change_24h_pct": 12.0,
    "rvol50": 5.0,
    "market_cap_usd": 50_000_000.0,
    "quote_volume_24h_usd": 24_000_000.0,
    "rel_strength_pp": 12.0,
}


class ConditionOrderTest(unittest.TestCase):
    def test_order_matches_documented_contract(self):
        results = ss.evaluate(PASSING)
        self.assertEqual(
            [r.label for r in results],
            ["24h涨幅", "RVOL50", "流通市值", "24h成交额", "相对BTC强度"],
        )

    def test_all_pass(self):
        results = ss.evaluate(PASSING)
        self.assertEqual(ss.score(results), 5)
        self.assertEqual(ss.classify(5), settings.TIER_STRONG)
        self.assertEqual(ss.summarize(results), "5/5")


class BoundaryTest(unittest.TestCase):
    def _failed(self, key, value):
        values = dict(PASSING, **{key: value})
        results = ss.evaluate(values)
        return [r.label for r in results if not r.passed]

    def test_change_boundary(self):
        self.assertEqual(self._failed("change_24h_pct", 10.0), [])
        self.assertEqual(self._failed("change_24h_pct", 9.99), ["24h涨幅"])

    def test_rvol_boundary(self):
        self.assertEqual(self._failed("rvol50", 3.0), [])
        self.assertEqual(self._failed("rvol50", 2.99), ["RVOL50"])

    def test_market_cap_is_a_band(self):
        self.assertEqual(self._failed("market_cap_usd", 10_000_000.0), [])
        self.assertEqual(self._failed("market_cap_usd", 10_000_000_000.0), [])
        self.assertEqual(self._failed("market_cap_usd", 9_999_999.0), ["流通市值"])
        self.assertEqual(self._failed("market_cap_usd", 10_000_000_001.0), ["流通市值"])

    def test_volume_boundary(self):
        self.assertEqual(self._failed("quote_volume_24h_usd", 10_000_000.0), [])
        self.assertEqual(self._failed("quote_volume_24h_usd", 9_999_999.0), ["24h成交额"])

    def test_relative_strength_boundary(self):
        self.assertEqual(self._failed("rel_strength_pp", 5.0), [])
        self.assertEqual(self._failed("rel_strength_pp", 4.99), ["相对BTC强度"])


class MissingDataTest(unittest.TestCase):
    def test_none_never_passes(self):
        for key in PASSING:
            failed = self._failed(key, None)
            self.assertTrue(failed, f"{key}=None 不应被判为通过")

    def test_missing_never_counts_toward_tier(self):
        results = ss.evaluate({k: None for k in PASSING})
        self.assertEqual(ss.score(results), 0)
        self.assertIsNone(ss.classify(0))

    def _failed(self, key, value):
        values = dict(PASSING, **{key: value})
        return [r.label for r in ss.evaluate(values) if not r.passed]


class TierTest(unittest.TestCase):
    def test_watch_tier(self):
        self.assertEqual(ss.classify(4), settings.TIER_WATCH)

    def test_below_watch_is_not_listed(self):
        self.assertIsNone(ss.classify(3))
        self.assertIsNone(ss.classify(0))


if __name__ == "__main__":
    unittest.main()
