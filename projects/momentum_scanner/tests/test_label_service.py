"""标签服务的离线测试：只喂自己造的 K 线，不碰网络也不读文件。"""

import unittest

from projects.momentum_scanner.clients.binance import Candle
from projects.momentum_scanner.services import label_service as labels
from projects.momentum_scanner.tests.helpers import HOUR_MS, NOW_MS, candle, flat_candles, make_candidate


def vertical_then_flat() -> list[Candle]:
    """46 小时横盘 + 最后 2 小时垂直拉升：典型的「末端爆发」。"""
    quiet = flat_candles(46, price=1.0, volume=10_000.0,
                         end_open_ms=NOW_MS - 3 * HOUR_MS)
    return quiet + [
        candle(NOW_MS - 2 * HOUR_MS, 1.0, 1.30, 1.0, 1.30, 900_000.0),
        candle(NOW_MS - HOUR_MS, 1.30, 1.70, 1.30, 1.70, 2_000_000.0),
    ]


def steady_climb() -> list[Candle]:
    """48 小时均匀爬升，每 6 小时一次浅回踩。"""
    result: list[Candle] = []
    price = 1.0
    for i in range(48):
        start = price
        price = 1.0 + i * 0.02          # 一路向上
        if i % 6 == 5:                   # 回踩一下再继续
            price -= 0.02
        result.append(candle(NOW_MS - (48 - i) * HOUR_MS, start,
                             max(start, price) * 1.004,
                             min(start, price) * 0.996, price, 100_000.0))
    return result


class MicrostructureTest(unittest.TestCase):
    def test_too_few_candles_is_rejected(self):
        self.assertIsNone(labels.microstructure(flat_candles(5)))

    def test_a_vertical_tail_is_reported_as_tail_loaded(self):
        features = labels.microstructure(vertical_then_flat())

        # 全部涨幅都发生在最后 2 小时 → 份额接近 1
        self.assertGreater(features["last_4h_share_of_window_move"], 0.9)
        # 价格就贴在区间最高价上
        self.assertAlmostEqual(features["retained_from_window_high_pct"], 0.0, places=6)
        # 一路直接上去，几乎没有回撤（注意不是 0：见下面那个「自己比自己」的反例）
        self.assertGreater(features["max_retrace_from_running_high_pct"], -1.0)

    def test_a_steady_climb_is_not_tail_loaded(self):
        features = labels.microstructure(steady_climb())

        self.assertLess(features["last_4h_share_of_window_move"], 0.2)
        # 有台阶，回撤就明显比「一路直上」那档更深（那边是 −0.1%）
        self.assertLess(features["max_retrace_from_running_high_pct"], -0.5)

    def test_retrace_is_measured_from_the_running_high(self):
        """已经冲高又回落 20% 的票，不能被当成「贴着最高价」。

        这是最容易看错的一类：涨幅依然很好看，但价格其实已经从高点掉下来了。
        """
        candles = flat_candles(36, price=1.0) + [
            candle(NOW_MS - 12 * HOUR_MS, 1.0, 2.0, 1.0, 2.0, 3_000_000.0),
            *[
                candle(NOW_MS - (11 - i) * HOUR_MS, 1.6, 1.65, 1.55, 1.6, 500_000.0)
                for i in range(11)
            ],
        ]
        features = labels.microstructure(candles)

        self.assertAlmostEqual(features["retained_from_window_high_pct"], -20.0, places=1)
        # 最深那一下是 1.55/2.00 − 1 = −22.5%，比「当前离高点 −20%」更深
        self.assertLessEqual(features["max_retrace_from_running_high_pct"], -20.0)
        self.assertGreater(features["hours_since_window_high"], 0)

    def test_hourly_series_is_bounded(self):
        """两个逐小时序列只给最近 24/25 个点——状态太大既贵又没必要。"""
        features = labels.microstructure(flat_candles(48))

        self.assertEqual(len(features["hourly_close_pct_from_t_minus_24h"]), 25)
        self.assertEqual(len(features["hourly_volume_vs_window_median"]), 24)


class MarketCapBandTest(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(labels.market_cap_band(50e9), "large_cap")
        self.assertEqual(labels.market_cap_band(2e9), "mid_cap")
        self.assertEqual(labels.market_cap_band(3e8), "small_cap")
        self.assertEqual(labels.market_cap_band(9e7), "micro_cap")

    def test_missing_market_cap_has_no_band(self):
        self.assertIsNone(labels.market_cap_band(None))
        self.assertIsNone(labels.market_cap_band(0))


class BuildStateTest(unittest.TestCase):
    def test_state_carries_the_scanner_readings(self):
        candidate = make_candidate(change_24h_pct=41.2, rvol50=6.3)

        state = labels.build_state(candidate, {"x": 1}, btc_change_24h_pct=-0.4)

        self.assertEqual(state["asset"]["symbol"], "HOTUSDT")
        self.assertEqual(state["scan_time_readings_at_t0"]["change_24h_pct"], 41.2)
        self.assertEqual(state["scan_time_readings_at_t0"]["btc_change_24h_pct"], -1.0)
        self.assertEqual(state["price_shape_before_t0"], {"x": 1})

    def test_missing_derivatives_are_left_out(self):
        """缺的字段整条略去，不写 0——写 0 等于告诉模型「资金费率正好是 0」。"""
        candidate = make_candidate()
        candidate.oi_change_24h_pct = None
        candidate.funding_8h_pct = None

        state = labels.build_state(candidate, {})

        self.assertNotIn("derivatives_at_t0", state)

    def test_derivatives_show_up_when_present(self):
        candidate = make_candidate()
        candidate.oi_change_24h_pct = 80.0
        candidate.funding_8h_pct = 0.2

        state = labels.build_state(candidate, {})

        self.assertEqual(state["derivatives_at_t0"]["oi_change_24h_pct"], 80.0)

    def test_notes_say_there_is_no_lookahead(self):
        state = labels.build_state(make_candidate(), {})

        self.assertTrue(any("T0 之后" in note for note in state["notes"]))


class ParseAnswersTest(unittest.TestCase):
    """字段名和问题 id 是两套名字，踩过一次坑：``p_exhaustion`` 配问题 ``exhaustion``。

    第一版按字段名去查答案，四个 noul 全部静默落空，落盘记录里只剩 shape_*。
    所以这里直接按**真实响应形状**断言，别只测自己拼的字典。
    """

    RESPONSE = {
        "model": "jev-1.13.0",
        "answers": {
            "exhaustion": {"type": "noul", "noul": 0.17},
            "orderly": {"type": "noul", "noul": 0.66},
            "hype": {"type": "noul", "noul": 0.51},
            "dip_support": {"type": "noul", "noul": 0.6},
            "shape": {
                "type": "choice",
                "choice": "vertical_blowoff",
                "probabilities": {
                    "vertical_blowoff": 0.49,
                    "orderly_trend": 0.34,
                    "base_breakout": 0.17,
                    "choppy_junk": 0.0,
                },
            },
        },
        "usage": {"input_tokens": 1808, "output_tokens": 132},
    }

    def test_every_label_field_is_filled(self):
        parsed = labels.parse_answers(self.RESPONSE)

        self.assertEqual(set(parsed), {name for name, _id, _kind in labels.LABEL_FIELDS})

    def test_values_are_flattened(self):
        parsed = labels.parse_answers(self.RESPONSE)

        self.assertEqual(parsed["p_exhaustion"], 0.17)
        self.assertEqual(parsed["shape_vertical_blowoff"], 0.49)
        self.assertEqual(parsed["shape_choppy_junk"], 0.0)

    def test_missing_answers_are_skipped_not_zeroed(self):
        parsed = labels.parse_answers({"answers": {"orderly": {"type": "noul", "noul": 0.9}}})

        self.assertEqual(parsed, {"p_orderly": 0.9})

    def test_empty_response_yields_nothing(self):
        self.assertEqual(labels.parse_answers({}), {})


class RecordTest(unittest.TestCase):
    def test_round_trip(self):
        record = labels.LabelRecord(
            snapshot="2026-10-08T041624Z",
            symbol="METUSDT",
            tier="强势候选",
            entry_price=0.469,
            model="jev-1.13.0",
            labeled_utc="2026-10-09T17:22:57+00:00",
            labels={"p_exhaustion": 0.17},
            usage={"input_tokens": 1808, "output_tokens": 132},
        )

        self.assertEqual(labels.LabelRecord.from_dict(record.to_dict()), record)
        self.assertEqual(record.key, "2026-10-08T041624Z:METUSDT")
