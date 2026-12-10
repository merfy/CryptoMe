"""合约杠杆客户端：OI 变化与资金费率的归一化。全部离线。"""

import unittest

from projects.momentum_scanner.clients.binance_futures import BinanceFuturesClient, HOUR_MS, OI_WINDOW_HOURS


class FakeApi:
    """按路径分发的假接口，同时记录调用次数。"""

    def __init__(self, oi_points=(), funding_rate=None, interval_hours=8.0, perps=None):
        self.oi_points = list(oi_points)
        self.funding_rate = funding_rate
        self.interval_hours = interval_hours
        self.calls = []
        self.perps = perps if perps is not None else ["AAAUSDT"]

    def __call__(self, url, params, timeout, proxy):
        path = url.split("fapi.binance.com", 1)[-1]
        self.calls.append((path, dict(params)))
        if path == "/fapi/v1/exchangeInfo":
            return {
                "symbols": [
                    {"symbol": s, "status": "TRADING", "contractType": "PERPETUAL",
                     "quoteAsset": "USDT"}
                    for s in self.perps
                ]
            }
        if path == "/fapi/v1/fundingInfo":
            return [{"symbol": "AAAUSDT", "fundingIntervalHours": self.interval_hours}]
        if path == "/futures/data/openInterestHist":
            return [
                {"symbol": "AAAUSDT", "sumOpenInterestValue": str(v), "timestamp": int(t)}
                for t, v in self.oi_points
            ]
        if path == "/fapi/v1/premiumIndex":
            if self.funding_rate is None:
                return {}
            return {"symbol": "AAAUSDT", "lastFundingRate": str(self.funding_rate)}
        if path == "/fapi/v1/fundingRate":
            if self.funding_rate is None:
                return []
            return [{"symbol": "AAAUSDT", "fundingRate": str(self.funding_rate),
                     "fundingTime": int(params.get("endTime") or 0)}]
        raise AssertionError(f"未预期的路径 {path}")


def hourly_points(start_ms, values):
    return [(start_ms + i * HOUR_MS, v) for i, v in enumerate(values)]


BASE_MS = 1_800_000_000_000


class LeverageSnapshotTest(unittest.TestCase):
    def make(self, **kwargs):
        api = FakeApi(**kwargs)
        client = BinanceFuturesClient(fetch=api)
        return client, api

    def test_oi_change_over_24h(self):
        # 24 小时前 1000 万 → 现在 2000 万 = +100%
        client, _ = self.make(
            oi_points=hourly_points(BASE_MS, [10_000_000.0] + [20_000_000.0] * 24),
            funding_rate=0.0005,
        )
        snap = client.leverage_snapshot("AAAUSDT")
        self.assertAlmostEqual(snap.oi_change_24h_pct, 100.0)
        self.assertAlmostEqual(snap.window_hours, 24.0)
        self.assertAlmostEqual(snap.oi_notional_usd, 20_000_000.0)

    def test_funding_is_normalized_to_8h(self):
        """4 小时结算的费率要折算成 8 小时等价值，否则和 8h 结算的币没法比。"""
        client, _ = self.make(
            oi_points=hourly_points(BASE_MS, [1_000_000.0] * 25), funding_rate=0.0005,
            interval_hours=4.0,
        )
        snap = client.leverage_snapshot("AAAUSDT")
        self.assertAlmostEqual(snap.funding_8h_pct, 0.10)  # 0.0005 × 2 × 100
        self.assertAlmostEqual(snap.funding_interval_hours, 4.0)

    def test_funding_interval_defaults_to_8h(self):
        client, _ = self.make(
            oi_points=hourly_points(BASE_MS, [1_000_000.0] * 25),
            funding_rate=0.001, interval_hours=None,
        )
        snap = client.leverage_snapshot("AAAUSDT")
        self.assertAlmostEqual(snap.funding_8h_pct, 0.10)

    def test_picks_point_closest_to_24h_ago(self):
        """序列开头缺几个点时，不能直接拿第一个点当基线。"""
        # 只有 t-30h 和 t-24h 两个点，应该选 t-24h 那个
        points = [(BASE_MS, 1_000_000.0), (BASE_MS + 6 * HOUR_MS, 2_000_000.0)]
        points += [(BASE_MS + 30 * HOUR_MS, 2_000_000.0)]
        client, _ = self.make(oi_points=points, funding_rate=0.0)
        snap = client.leverage_snapshot("AAAUSDT")
        self.assertAlmostEqual(snap.window_hours, 24.0)
        self.assertAlmostEqual(snap.oi_change_24h_pct, 0.0)

    def test_short_window_returns_none(self):
        """跨度不到 20 小时：宁可 unknown，也不拿 3 小时去套「24h +50%」。"""
        points = [(BASE_MS, 1_000_000.0), (BASE_MS + HOUR_MS, 5_000_000.0),
                  (BASE_MS + 3 * HOUR_MS, 9_000_000.0)]
        client, _ = self.make(oi_points=points, funding_rate=0.001)
        self.assertIsNone(client.leverage_snapshot("AAAUSDT"))

    def test_single_point_returns_none(self):
        client, _ = self.make(oi_points=[(BASE_MS, 1_000_000.0)], funding_rate=0.001)
        self.assertIsNone(client.leverage_snapshot("AAAUSDT"))

    def test_empty_history_returns_none(self):
        client, _ = self.make(oi_points=[], funding_rate=0.001)
        self.assertIsNone(client.leverage_snapshot("AAAUSDT"))

    def test_zero_baseline_returns_none(self):
        points = hourly_points(BASE_MS, [0.0] + [1_000_000.0] * 24)
        client, _ = self.make(oi_points=points, funding_rate=0.001)
        self.assertIsNone(client.leverage_snapshot("AAAUSDT"))

    def test_missing_funding_returns_none(self):
        points = hourly_points(BASE_MS, [1_000_000.0] * 25)
        client, _ = self.make(oi_points=points, funding_rate=None)
        self.assertIsNone(client.leverage_snapshot("AAAUSDT"))

    def test_history_mode_asks_for_funding_history(self):
        """历史回放要取「该时点之前最后一次已结算的费率」，不能拿当前费率。"""
        points = hourly_points(BASE_MS, [1_000_000.0] * 25)
        client, api = self.make(oi_points=points, funding_rate=0.0002)
        end_ms = BASE_MS + 24 * HOUR_MS
        client.leverage_snapshot("AAAUSDT", end_time_ms=end_ms)

        oi_call = next(c for c in api.calls if c[0] == "/futures/data/openInterestHist")
        self.assertEqual(oi_call[1]["endTime"], end_ms)
        self.assertTrue(any(c[0] == "/fapi/v1/fundingRate" for c in api.calls))
        self.assertFalse(any(c[0] == "/fapi/v1/premiumIndex" for c in api.calls))


class MetadataTest(unittest.TestCase):
    def test_perp_symbols_filters_by_contract_and_quote(self):
        api = FakeApi(perps=["AAAUSDT", "BBBUSDT"])
        client = BinanceFuturesClient(fetch=api)
        self.assertEqual(client.perp_symbols(), {"AAAUSDT", "BBBUSDT"})

    def test_metadata_is_fetched_once(self):
        api = FakeApi(oi_points=hourly_points(BASE_MS, [1.0] * 25), funding_rate=0.0)
        client = BinanceFuturesClient(fetch=api)
        client.perp_symbols()
        client.perp_symbols()
        client.funding_intervals()
        client.funding_intervals()
        calls = [c[0] for c in api.calls]
        self.assertEqual(calls.count("/fapi/v1/exchangeInfo"), 1)
        self.assertEqual(calls.count("/fapi/v1/fundingInfo"), 1)


if __name__ == "__main__":
    unittest.main()
