import unittest
from datetime import timedelta, timezone

from projects.momentum_scanner.services import formatting as f


class PctTest(unittest.TestCase):
    def test_signed(self):
        self.assertEqual(f.format_pct(13.784), "+13.78%")
        self.assertEqual(f.format_pct(-0.964), "-0.96%")

    def test_none(self):
        self.assertEqual(f.format_pct(None), "-")

    def test_pp(self):
        self.assertEqual(f.format_pp(87.79), "+87.79pp")
        self.assertEqual(f.format_pp(None), "-")


class UsdTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(f.format_usd(22_800_000), "$22.8M")
        self.assertEqual(f.format_usd(1_100_000_000), "$1.1B")
        self.assertEqual(f.format_usd(24_600), "$24.6K")
        self.assertEqual(f.format_usd(842), "$842")

    def test_none(self):
        self.assertEqual(f.format_usd(None), "-")


class PriceTest(unittest.TestCase):
    def test_by_magnitude(self):
        self.assertEqual(f.format_price(28_640.5), "28,640.50")
        self.assertEqual(f.format_price(282.9), "282.9")
        self.assertEqual(f.format_price(1.844), "1.844")
        self.assertEqual(f.format_price(0.3414), "0.34140")
        self.assertEqual(f.format_price(0.000000725), "0.00000073")

    def test_invalid(self):
        self.assertEqual(f.format_price(None), "-")
        self.assertEqual(f.format_price(0), "-")


class RvolTest(unittest.TestCase):
    def test_value(self):
        self.assertEqual(f.format_rvol(16.872206107850333), "16.87x")
        self.assertEqual(f.format_rvol(None), "-")


class TimeTest(unittest.TestCase):
    def test_utc_compact(self):
        self.assertEqual(f.format_utc("2026-09-30T08:44:09+00:00"), "09-30 08:44:09")

    def test_z_suffix(self):
        self.assertEqual(f.format_utc("2026-09-30T08:44:09Z"), "09-30 08:44:09")

    def test_naive_treated_as_utc(self):
        self.assertEqual(f.format_utc("2026-09-30T08:44:09"), "09-30 08:44:09")

    def test_none_and_garbage(self):
        self.assertEqual(f.format_utc(None), "-")
        self.assertEqual(f.format_utc("not-a-date"), "not-a-date")

class DurationTest(unittest.TestCase):
    def test_seconds(self):
        self.assertEqual(f.format_duration(0), "0 秒")
        self.assertEqual(f.format_duration(42.4), "42 秒")

    def test_minutes_and_hours(self):
        self.assertEqual(f.format_duration(83), "1 分 23 秒")
        self.assertEqual(f.format_duration(3700), "1 时 1 分")

    def test_unknown_stays_a_placeholder(self):
        """2026-10-11 之前的快照没记这个字段——不编数字，也不写 0 秒。"""
        self.assertEqual(f.format_duration(None), f.PLACEHOLDER)
        self.assertEqual(f.format_duration(-1), f.PLACEHOLDER)


class LocalTimeTest(unittest.TestCase):
    """界面按本地时区显示。测试固定成 UTC+8，不然结果跟着跑测试的机器变。"""

    TZ = timezone(timedelta(hours=8))

    def test_shifts_the_clock(self):
        self.assertEqual(
            f.format_local("2026-09-30T08:44:09+00:00", tz=self.TZ), "09-30 16:44:09"
        )

    def test_crosses_the_date_line(self):
        # UTC 的 20:00 已经是 UTC+8 的第二天 04:00——跨日算错是最典型的时区 bug。
        self.assertEqual(
            f.format_local("2026-09-30T20:00:00+00:00", tz=self.TZ), "10-01 04:00:00"
        )

    def test_prints_no_timezone_marker(self):
        """界面上不印 CST / UTC+08:00：一屏里到处是时区缩写比没有更吵。"""
        stamp = f.format_local("2026-09-30T08:44:09+00:00", tz=self.TZ)
        for marker in ("UTC", "CST", "+08", "GMT"):
            self.assertNotIn(marker, stamp)

    def test_keeps_the_utc_caliber_intact(self):
        # 同一个时刻，format_utc 不受本地时区影响。
        self.assertEqual(f.format_utc("2026-09-30T20:00:00+00:00"), "09-30 20:00:00")

    def test_none_and_garbage(self):
        self.assertEqual(f.format_local(None), "-")
        self.assertEqual(f.format_local("not-a-date"), "not-a-date")

    def test_accepts_a_zone_name_from_the_browser(self):
        """看板把 `st.context.timezone` 原样丢进来，是个 IANA 名字而不是 tzinfo。"""
        self.assertEqual(
            f.format_local("2026-09-30T08:44:09+00:00", tz="Asia/Shanghai"), "09-30 16:44:09"
        )

    def test_an_unrecognised_zone_name_falls_back_to_the_machine(self):
        """时区名是浏览器给的，可能是垃圾值。认不认识不重要，页面不能因此挂掉。"""
        expected = f.format_local("2026-09-30T08:44:09+00:00")

        self.assertEqual(f.format_local("2026-09-30T08:44:09+00:00", tz="Mars/Olympus"), expected)

    def test_resolve_tz_passes_a_tzinfo_straight_through(self):
        self.assertIs(f.resolve_tz(self.TZ), self.TZ)
        self.assertIsNone(f.resolve_tz(None))

    def test_without_date_keeps_only_the_clock(self):
        self.assertEqual(
            f.format_local("2026-09-30T08:44:09+00:00", tz=self.TZ, with_date=False),
            "16:44:09",
        )


if __name__ == "__main__":
    unittest.main()
