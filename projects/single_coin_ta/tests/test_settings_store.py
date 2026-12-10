"""参数、数据入口与信号快照落盘（docs/03 第 4.6 / 5.4 / 6.3 节）。"""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from projects.single_coin_ta.clients.binance import closed_candles, load_cache, month_strings, parse_candles
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import signal_service
from projects.single_coin_ta.store import signals as signal_store
from projects.single_coin_ta.tests import helpers


class SettingsTest(unittest.TestCase):
    def test_param_grid_is_the_documented_product(self):
        cells = settings.grid()

        # 文档 6.3 的表格是四个二维参数 ⇒ 2×2×2×2 = 16 格。
        self.assertEqual(len(cells), 16)
        self.assertEqual(len({tuple(sorted(cell.items())) for cell in cells}), 16)
        for cell in cells:
            self.assertEqual(set(cell), set(settings.PARAM_GRID))
        self.assertEqual({cell["REGIME_MA_LONG_BARS"] for cell in cells}, {150, 210})
        self.assertEqual({cell["ENTRY_DONCHIAN_BARS"] for cell in cells}, {20, 55})
        self.assertEqual({cell["EXIT_STOP_ATR_MULT"] for cell in cells}, {2.0, 3.0})
        self.assertEqual({cell["EXIT_TRAIL_ATR_MULT"] for cell in cells}, {3.0, 4.0})

    def test_defaults_are_the_documented_values(self):
        params = settings.resolve_params()

        self.assertEqual(params["REGIME_MA_LONG_BARS"], 210)
        self.assertEqual(params["REGIME_SLOPE_BARS"], 20)
        self.assertEqual(params["REGIME_MIN_HISTORY_BARS"], 230)
        self.assertEqual(params["ENTRY_DONCHIAN_BARS"], 20)
        self.assertEqual(params["EXIT_STOP_ATR_MULT"], 2.0)
        self.assertEqual(params["EXIT_TRAIL_ATR_MULT"], 3.0)
        self.assertEqual(params["EXIT_TRAIL_LOOKBACK_BARS"], 20)

    def test_resolve_params_returns_a_copy(self):
        first = settings.resolve_params()
        first["ENTRY_DONCHIAN_BARS"] = 999

        self.assertEqual(settings.resolve_params()["ENTRY_DONCHIAN_BARS"], 20)

    def test_round_trip_cost_is_0_3pp(self):
        self.assertAlmostEqual(settings.ROUND_TRIP_COST_PCT, 0.3)

    def test_symbol_level_exclusions(self):
        self.assertTrue(settings.is_excluded_symbol("USDCUSDT"))
        self.assertTrue(settings.is_excluded_symbol("ETHUPUSDT"))
        self.assertTrue(settings.is_excluded_symbol("BTCBULLUSDT"))
        self.assertFalse(settings.is_excluded_symbol("BTCUSDT"))
        self.assertFalse(settings.is_excluded_symbol("SUPERUSDT"))

    def test_tokenized_assets_need_the_coin_id(self):
        self.assertTrue(settings.is_tokenized_asset("Tesla xStock", "tesla-xstock"))
        self.assertFalse(settings.is_tokenized_asset("Conflux", "conflux-token"))


class DataEntryTest(unittest.TestCase):
    def test_parse_candles_reads_the_archive_column_order(self):
        rows = [
            ["1502928000000", "100.0", "110.0", "90.0", "105.0", "1.5", "1502937599999",
             "152.25", "10", "0.7", "71.0", "0"],
        ]

        candles = parse_candles(rows)

        self.assertEqual(len(candles), 1)
        self.assertEqual(candles[0].open_time_ms, 1_502_928_000_000)
        self.assertAlmostEqual(candles[0].close, 105.0)
        self.assertAlmostEqual(candles[0].quote_volume, 152.25)

    def test_bad_rows_are_skipped_not_raised(self):
        self.assertEqual(parse_candles([["x"], ["1", "2"]]), [])

    def test_timestamps_normalize_from_ms_and_us(self):
        # 旧归档是毫秒（1.7e12），2025 之后换成了微秒（1.7e15）。两种都要读成毫秒。
        ms_row = ["1704067200000", "100.0", "110.0", "90.0", "105.0", "1.5", "0", "152.25",
                  "10", "0.7", "71.0", "0"]
        us_row = ["1704067200000000", "100.0", "110.0", "90.0", "105.0", "1.5", "0", "152.25",
                  "10", "0.7", "71.0", "0"]

        self.assertEqual(parse_candles([ms_row])[0].open_time_ms, 1_704_067_200_000)
        self.assertEqual(parse_candles([us_row])[0].open_time_ms, 1_704_067_200_000)

    def test_load_cache_normalizes_a_legacy_microsecond_cache(self):
        # 早期版本把微秒直接写进了缓存，读回来也必须折成毫秒，否则 date.fromtimestamp 会炸。
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "BTCUSDT.csv"
            path.write_text(
                "open_time_ms,open,high,low,close,volume,quote_volume\n"
                "1704067200000000,100,110,90,105,1.5,152.25\n",
                encoding="utf-8",
            )

            candles = load_cache(path)

            self.assertEqual(len(candles), 1)
            self.assertEqual(candles[0].open_time_ms, 1_704_067_200_000)
            self.assertEqual(date.fromtimestamp(candles[0].open_time_ms / 1000).isoformat(), "2024-01-01")

    def test_closed_candles_drops_the_unfinished_last_bar(self):
        daily = helpers.ramp(5)

        self.assertEqual(len(closed_candles(daily)), 4)
        # 给了 now_ms 就按时间过滤，最后一根刚好走完时保留。
        boundary = daily[-1].open_time_ms + settings.DAY_MS
        self.assertEqual(len(closed_candles(daily, settings.DAY_MS, boundary)), 5)

    def test_month_strings_covers_both_ends(self):
        self.assertEqual(
            month_strings(date(2024, 1, 5), date(2024, 3, 20)),
            ["2024-01", "2024-02", "2024-03"],
        )


class SignalStoreTest(unittest.TestCase):
    def setUp(self):
        self.signal = signal_service.evaluate(
            "AAAUSDT", helpers.ramp(240, start=100.0, step=1.0)
        )

    def test_snapshot_keeps_the_documented_fields(self):
        payload = signal_store.signal_to_dict(self.signal)

        for key in ("symbol", "as_of_ms", "interval", "rule_version", "regime", "signal", "params"):
            self.assertIn(key, payload)
        self.assertEqual(payload["symbol"], "AAAUSDT")
        self.assertEqual(payload["rule_version"], settings.RULE_VERSION)
        self.assertEqual(payload["params"], settings.DEFAULT_PARAMS)
        self.assertIn("state", payload["regime"])
        self.assertIn("donchian_upper", payload["signal"])

    def test_write_then_list_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = signal_store.write_signal(self.signal, data_dir=Path(tmp))

            self.assertTrue(signal_store.SIGNAL_NAME_RE.match(path.stem))
            self.assertEqual(path.parent.name, "AAAUSDT")
            listed = signal_store.list_signals("AAAUSDT", data_dir=Path(tmp))
            self.assertEqual(listed, [path])
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), signal_store.signal_to_dict(self.signal))
            self.assertEqual(signal_store.list_signals("NOPEUSDT", data_dir=Path(tmp)), [])


if __name__ == "__main__":
    unittest.main()
