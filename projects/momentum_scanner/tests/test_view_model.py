import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services import formatting as fmt
from projects.momentum_scanner.services import plan_service
from projects.momentum_scanner.services import view_model as vm
from projects.momentum_scanner.services.veto_service import STATUS_PASSED, STATUS_TRIGGERED, STATUS_UNKNOWN
from projects.momentum_scanner.tests.helpers import make_candidate, make_result

try:
    from projects.momentum_scanner.services.veto_service import VetoHit
except ImportError:  # pragma: no cover
    VetoHit = None


class ButtonClick:
    """最小化的按钮列点击态：支持属性取值（和 Streamlit 那个对象一样）。"""

    def __init__(self, row):
        self.row = row


class FilterTest(unittest.TestCase):
    def setUp(self):
        self.strong = make_candidate("AAAUSDT", name="Alpha", score=5)
        self.watch = make_candidate("BBBUSDT", name="Beta", score=4)
        self.broken = make_candidate("CCCUSDT", name="Gamma", data_quality="映射未知")

    def test_all_hides_data_issues_by_default(self):
        kept = vm.filter_candidates([self.strong, self.watch, self.broken])
        self.assertEqual([c.symbol for c in kept], ["AAAUSDT", "BBBUSDT"])

    def test_show_data_issues_includes_them(self):
        kept = vm.filter_candidates([self.strong, self.broken], show_data_issues=True)
        self.assertEqual([c.symbol for c in kept], ["AAAUSDT", "CCCUSDT"])

    def test_tier_filter(self):
        kept = vm.filter_candidates(
            [self.strong, self.watch], tier_filter=vm.TIER_STRONG
        )
        self.assertEqual([c.symbol for c in kept], ["AAAUSDT"])

    def test_watch_filter(self):
        kept = vm.filter_candidates([self.strong, self.watch], tier_filter=vm.TIER_WATCH)
        self.assertEqual([c.symbol for c in kept], ["BBBUSDT"])

    def test_search_matches_symbol_name_and_id(self):
        for needle in ("aaausdt", "alpha", "hot", "AAA"):
            kept = vm.filter_candidates([self.strong], query=needle)
            self.assertEqual(len(kept), 1, needle)

    def test_search_is_case_insensitive_and_trimmed(self):
        self.assertEqual(len(vm.filter_candidates([self.strong], query="  alpha  ")), 1)

    def test_search_no_match(self):
        self.assertEqual(vm.filter_candidates([self.strong], query="zzz"), [])

    def test_hidden_note_reports_data_issue_filter(self):
        note = vm.hidden_data_issue_note([self.strong, self.broken], show_data_issues=False)
        self.assertIn("1 个资产", note)

    def test_hidden_note_is_quiet_when_checkbox_is_on(self):
        self.assertIsNone(vm.hidden_data_issue_note([self.broken], show_data_issues=True))

    def test_hidden_note_is_quiet_without_data_issues(self):
        self.assertIsNone(vm.hidden_data_issue_note([self.strong], show_data_issues=False))
        self.assertIsNone(vm.hidden_data_issue_note([], show_data_issues=False))


class ScanSummaryLineTest(unittest.TestCase):
    """候选表上面那行小字：扫描时间 + 用时（第 41、43 节，替掉原来的 `LIST_CAPTION`）。"""

    def test_carries_the_scan_time_and_the_duration(self):
        result = make_result([make_candidate()], duration_seconds=95)
        line = vm.scan_summary_line(result)

        self.assertIn(fmt.format_local(result.end_utc or result.scan_started_utc), line)
        self.assertIn("用时 1 分 35 秒", line)
        # 只有这两段：分档数量在筛选标签上写着，不再重复一遍。
        self.assertEqual(line.count(" · "), 1)

    def test_an_old_snapshot_without_a_duration_just_omits_that_part(self):
        """2026-10-11 之前的快照没记用时——整段不写（第 44 节）。

        原先写 `用时 -`，等于在候选表上面挂一句「这里本来有个数，但是我算不出来」。
        没有就不提，只留扫描时间。
        """
        result = make_result([make_candidate()], duration_seconds=None)
        line = vm.scan_summary_line(result)

        self.assertNotIn("用时", line)
        # 日期本身就带 `-`（09-30），所以占位符不能用 assertNotIn 查——直接钉整行。
        self.assertEqual(
            line, f"扫描 {fmt.format_local(result.end_utc or result.scan_started_utc)}"
        )

    def test_clock_follows_the_timezone_the_browser_reported(self):
        """第 27 节：时间按浏览器的时区走，不是服务端的。"""
        result = make_result([make_candidate()])

        self.assertIn(
            fmt.format_local(result.end_utc, tz="Asia/Shanghai"),
            vm.scan_summary_line(result, tz="Asia/Shanghai"),
        )

class ScanHealthWarningTest(unittest.TestCase):
    """扫描没取到数据时要说话，不能显示成「0 候选」（第 45 节）。"""

    def test_a_normal_scan_has_no_warning(self):
        self.assertIsNone(vm.scan_health_warning(make_result([make_candidate()])))

    def test_a_quiet_market_is_not_a_failure(self):
        """真的一个候选都没有（`full_computed=0`）但没有报错——不算失败。"""
        self.assertIsNone(vm.scan_health_warning(make_result([], full_computed=0)))

    def test_a_scan_that_computed_nothing_but_logged_errors_warns(self):
        result = make_result(
            [], full_computed=0, errors={"BTCUSDT": "HTTP 451 refused", "ZKUSDT": "HTTP 451"}
        )
        warning = vm.scan_health_warning(result)

        self.assertIsNotNone(warning)
        self.assertIn("2", warning)
        self.assertIn("扫描失败", warning)


class BatchPositionTest(unittest.TestCase):
    def test_shows_the_cutoff_time_not_a_file_path(self):
        """以前这里印的是快照的完整绝对路径，又长又没信息量（第 39 节）。"""
        result = make_result([make_candidate()])
        line = vm.batch_position_line(30, 31, result)

        self.assertIn("第 31 / 31 批", line)
        self.assertIn("数据截止", line)
        self.assertNotIn("UTC", line)  # 第 27 节：界面上不再印时区
        self.assertNotIn("/Users", line)  # 不能再漏出路径（「31 / 31」里那个斜杠不算）
        self.assertNotIn(".json", line)

    def test_falls_back_to_scan_start_when_cutoff_is_missing(self):
        result = make_result([make_candidate()], end_utc=None)
        self.assertIn(
            fmt.format_local(result.scan_started_utc), vm.batch_position_line(0, 1, result)
        )

    def test_the_not_latest_marker_moved_to_the_composed_line(self):
        """第 51 节起「不是最新一批」由 app 拼在合并行（含历史统计）末尾。"""
        result = make_result([make_candidate()])

        self.assertNotIn("不是最新一批", vm.batch_position_line(0, 3, result))
        self.assertNotIn("不是最新一批", vm.batch_position_line(2, 3, result))

    def test_the_batch_line_no_longer_counts_tiers(self):
        """第 48/51 节：候选数量图本身就是两档堆叠，批次行不再带「强势 / 观察」。"""
        strong = make_candidate("AAAUSDT", score=5)
        watch = make_candidate("BBBUSDT", score=4)
        result = make_result([strong, watch])

        self.assertNotIn("强势", vm.batch_position_line(0, 1, result))
        self.assertNotIn("观察", vm.batch_position_line(0, 1, result))

class FreshnessNoteTest(unittest.TestCase):
    """第 56 节：最新一批超过一天没更新，页面上要标出来。"""

    def test_fresh_data_has_no_note(self):
        now = datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc)
        result = make_result(end_utc="2026-10-12T08:00:00+00:00")

        self.assertIsNone(vm.freshness_note(result, now=now))

    def test_stale_data_gets_an_age_note(self):
        now = datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc)
        result = make_result(end_utc="2026-10-12T08:00:00+00:00")

        note = vm.freshness_note(result, now=now)
        self.assertIsNotNone(note)
        self.assertIn("32 小时前", note)
        self.assertIn("可能已过期", note)

    def test_missing_or_broken_stamp_returns_none(self):
        self.assertIsNone(
            vm.freshness_note(make_result(end_utc="", scan_started_utc=""))
        )
        self.assertIsNone(
            vm.freshness_note(make_result(end_utc="not-a-date", scan_started_utc=""))
        )

    def test_falls_back_to_scan_start_time(self):
        now = datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc)
        result = make_result(end_utc="", scan_started_utc="2026-10-12T08:00:00+00:00")

        self.assertIsNotNone(vm.freshness_note(result, now=now))


class CandidateRowsTest(unittest.TestCase):
    def test_columns_match_the_reference_ui(self):
        rows = vm.candidate_rows([make_candidate()])
        self.assertEqual(tuple(rows[0].keys()), vm.CANDIDATE_COLUMNS)

    def test_values_are_formatted(self):
        row = vm.candidate_rows([make_candidate()])[0]
        self.assertEqual(row["交易对"], "HOTUSDT")
        self.assertEqual(row["滚动24h涨幅"], "+12.00%")
        self.assertEqual(row["RVOL50"], "5.00x")
        self.assertEqual(row["流通市值"], "$50.0M")
        self.assertEqual(row["相对BTC强度"], "+13.00pp")
        self.assertEqual(row["满足条件数量"], "5/5")
        self.assertEqual(row["等级"], settings.TIER_STRONG)

    def test_missing_values_render_as_placeholder(self):
        row = vm.candidate_rows([make_candidate(market_cap_usd=None, rel_strength_pp=None)])[0]
        self.assertEqual(row["流通市值"], "-")
        self.assertEqual(row["相对BTC强度"], "-")

    def test_binance_link_is_built_from_asset(self):
        row = vm.candidate_rows([make_candidate("0GUSDT")])[0]
        self.assertIn("0G_USDT", row["Binance现货核验"])


class DetailTest(unittest.TestCase):
    def test_condition_rows_are_numbered_like_the_reference(self):
        rows = vm.condition_rows(make_candidate())
        self.assertEqual(rows[0]["条件"], "0. 24h涨幅")
        self.assertEqual(rows[0]["是否通过"], "通过")
        self.assertEqual(rows[0]["阈值"], ">=10%")
        self.assertEqual(rows[4]["条件"], "4. 相对BTC强度")

    def test_condition_rows_flag_failures(self):
        from projects.momentum_scanner.services.scoring_service import ConditionResult

        candidate = make_candidate(
            score=4,
            conditions=[
                ConditionResult("change_24h_pct", "24h涨幅", 12.0, ">=10%", True),
                ConditionResult("rvol50", "RVOL50", 5.0, ">=3x", True),
                ConditionResult("market_cap_usd", "流通市值", 50_000_000.0,
                                "10,000,000~10,000,000,000 USD", True),
                ConditionResult("quote_volume_24h_usd", "24h成交额", 3_300_000.0,
                                ">=10,000,000 USD", False),
                ConditionResult("rel_strength_pp", "相对BTC强度", 13.0, ">=5 个百分点", True),
            ],
        )
        rows = vm.condition_rows(candidate)
        self.assertEqual(rows[3]["是否通过"], "未通过")
        self.assertEqual(rows[3]["条件"], "3. 24h成交额")

    def test_veto_rows_put_triggered_first(self):
        candidate = make_candidate(
            veto=[
                VetoHit("VETO_UNLOCK", STATUS_UNKNOWN, "缺少解锁日历数据"),
                VetoHit("VETO_LIQUIDITY", STATUS_TRIGGERED, "价差 0.8% 超过阈值"),
                VetoHit("VETO_VOLUME_QUALITY", STATUS_PASSED, "可信成交占比 62%"),
            ]
        )
        rows = vm.veto_rows(candidate)
        self.assertEqual([r["状态"] for r in rows], ["已命中", "数据不足", "通过"])

    def test_veto_rows_label_advisory_distribution(self):
        """观察项命中不能写成「已命中」，否则和真正的否决项混在一起。"""
        candidate = make_candidate(
            veto=[
                VetoHit("VETO_LIQUIDITY", STATUS_TRIGGERED, "价差 0.8% 超过阈值"),
                VetoHit("VETO_DISTRIBUTION", STATUS_TRIGGERED, "命中 2 项：上影、爆量滞涨"),
            ]
        )
        rows = vm.veto_rows(candidate)
        self.assertEqual([r["状态"] for r in rows[:2]], ["已命中", "观察项"])
        self.assertEqual(rows[1]["代码"], "VETO_DISTRIBUTION")

    def test_detail_header_shows_mapping_gap(self):
        candidate = make_candidate("DIAUSDT", coingecko_id=None)
        self.assertIn("未映射", vm.detail_header(candidate))

    def test_detail_header_shows_mapping(self):
        self.assertIn("CoinGecko ID: hot", vm.detail_header(make_candidate()))


class TierFilterLabelsTest(unittest.TestCase):
    def test_counts_per_tier_with_stable_values(self):
        candidates = [
            make_candidate("AAAUSDT", tier=settings.TIER_STRONG),
            make_candidate("BBBUSDT", tier=settings.TIER_STRONG),
            make_candidate("CCCUSDT", tier=settings.TIER_WATCH),
        ]

        labels = vm.tier_filter_labels(candidates)

        # 键是稳定值（换一份快照也不会变），数量只出现在显示文本里
        self.assertEqual(list(labels), [vm.TIER_ALL, vm.TIER_STRONG, vm.TIER_WATCH])
        self.assertEqual(labels[vm.TIER_ALL], "全部 · 3")
        self.assertEqual(labels[vm.TIER_STRONG], "5/5 强势 · 2")
        self.assertEqual(labels[vm.TIER_WATCH], "4/5 观察 · 1")

    def test_empty_scan_counts_zero(self):
        self.assertEqual(vm.tier_filter_labels([])[vm.TIER_ALL], "全部 · 0")


class SelectedIndexTest(unittest.TestCase):
    def test_uses_the_selected_row(self):
        self.assertEqual(vm.selected_index([2], 5), 2)

    def test_empty_selection_falls_back_to_the_first_row(self):
        self.assertEqual(vm.selected_index([], 5), 0)

    def test_out_of_range_selection_falls_back(self):
        """勾掉几行之后上一次的选中下标可能已经越界，不能因此崩掉。"""
        self.assertEqual(vm.selected_index([9], 3), 0)
        self.assertEqual(vm.selected_index([-1], 3), 0)
        self.assertEqual(vm.selected_index([0], 0), 0)


class PickedIndexTest(unittest.TestCase):
    """横排币种标签的选中值 → 列表下标。"""

    def setUp(self):
        self.candidates = [
            make_candidate("AAAUSDT", score=5),
            make_candidate("BBBUSDT", score=5),
            make_candidate("CCCUSDT", score=4),
        ]

    def test_maps_symbol_to_position(self):
        self.assertEqual(vm.picked_index(self.candidates, "CCCUSDT"), 2)

    def test_nothing_picked_falls_back_to_the_first(self):
        self.assertEqual(vm.picked_index(self.candidates, None), 0)
        self.assertEqual(vm.picked_index(self.candidates, ""), 0)

    def test_symbol_no_longer_in_the_list_falls_back(self):
        """换筛选条件后上一次选的币可能已经不在列表里，不能因此崩掉。"""
        self.assertEqual(vm.picked_index(self.candidates, "ZZZUSDT"), 0)

    def test_empty_list_is_safe(self):
        self.assertEqual(vm.picked_index([], "AAAUSDT"), 0)


class DetailPanelTest(unittest.TestCase):
    def test_metrics_list_and_formatters(self):
        candidate = make_candidate(
            "AAAUSDT", change_24h_pct=12.345, rvol50=5.5, rel_strength_pp=-3.5
        )

        metrics = vm.detail_metrics(candidate)

        self.assertEqual(
            [label for label, _ in metrics],
            ["当前价格", "滚动24h涨幅", "RVOL50", "流通市值", "24h成交额", "相对BTC强度"],
        )
        values = dict(metrics)
        self.assertEqual(values["滚动24h涨幅"], fmt.format_pct(candidate.change_24h_pct))
        self.assertEqual(values["RVOL50"], fmt.format_rvol(candidate.rvol50))
        self.assertEqual(values["相对BTC强度"], fmt.format_pp(candidate.rel_strength_pp))

    def test_badge_colour_follows_the_tier(self):
        strong, strong_colour = vm.tier_badge(
            make_candidate("AAAUSDT", tier=settings.TIER_STRONG)
        )
        watch, watch_colour = vm.tier_badge(
            make_candidate("BBBUSDT", tier=settings.TIER_WATCH)
        )

        self.assertEqual((strong, strong_colour), (settings.TIER_STRONG, "green"))
        self.assertEqual((watch, watch_colour), (settings.TIER_WATCH, "orange"))

    def test_unranked_candidate_gets_a_label_not_a_blank(self):
        # 3/5 的币不进任何一档；helpers 在 tier 传 None 时会按分数回推，所以用低分构造。
        text, colour = vm.tier_badge(make_candidate("AAAUSDT", score=3))

        self.assertEqual(text, "未入选")
        self.assertEqual(colour, "gray")

    def test_binance_url_is_built_from_the_asset(self):
        self.assertTrue(vm.binance_trade_url(make_candidate("AAAUSDT")).endswith("/AAA_USDT"))


class ClampIndexTest(unittest.TestCase):
    """历史页翻批次用的下标：越界要夹回来，不能给空页面。"""

    def test_inside_the_range_is_untouched(self):
        self.assertEqual(vm.clamp_index(2, 5), 2)

    def test_both_ends_are_clamped(self):
        self.assertEqual(vm.clamp_index(9, 5), 4)
        self.assertEqual(vm.clamp_index(-3, 5), 0)

    def test_an_empty_list_still_gives_zero(self):
        self.assertEqual(vm.clamp_index(3, 0), 0)


if __name__ == "__main__":
    unittest.main()


class TierIconTest(unittest.TestCase):
    def test_tier_icons_are_distinct_per_tier(self):
        """三档必须落在三个不同的图标上，否则「用图标区分等级」是句空话。"""
        icons = {
            vm.tier_icon(make_candidate("AAAUSDT", score=5)),
            vm.tier_icon(make_candidate("BBBUSDT", score=4)),
            vm.tier_icon(make_candidate("CCCUSDT", score=3)),
        }

        self.assertEqual(len(icons), 3)
        self.assertNotIn("", icons)

    def test_menu_items_follow_the_list_and_carry_their_icon(self):
        strong = make_candidate("AAAUSDT", score=5)
        watch = make_candidate("BBBUSDT", score=4)
        result = make_result([strong, watch])

        items = vm.candidate_menu_items(result)

        self.assertEqual([symbol for symbol, _ in items], ["AAAUSDT", "BBBUSDT"])
        self.assertEqual([icon for _, icon in items], [vm.tier_icon(strong), vm.tier_icon(watch)])

    def test_menu_items_without_a_result(self):
        self.assertEqual(vm.candidate_menu_items(None), [])


class ChartRowsTest(unittest.TestCase):
    def test_one_row_per_metric_so_both_panels_can_share_one_chart(self):
        """长表：一个币 × 一个指标一行。两张图合成一张的代价就是先摊平。"""
        rows = vm.chart_rows(
            [
                make_candidate(
                    "AAAUSDT",
                    change_24h_pct=12.5,
                    rvol50=5.0,
                    quote_volume_24h_usd=24_000_000.0,
                )
            ]
        )

        self.assertEqual(len(rows), len(vm.CHART_METRICS))
        self.assertEqual([row["指标"] for row in rows], [title for _, _, title in vm.CHART_METRICS])
        self.assertEqual({row["交易对"] for row in rows}, {"AAA"})
        self.assertEqual({row["成交额标签"] for row in rows}, {"$24.0M"})

    def test_chart_rows_carry_raw_values_and_labels(self):
        rows = vm.chart_rows(
            [
                make_candidate(
                    "AAAUSDT",
                    change_24h_pct=12.5,
                    rvol50=5.0,
                    quote_volume_24h_usd=24_000_000.0,
                )
            ]
        )
        by_metric = {row["指标"]: row for row in rows}

        # 原始值给坐标轴，格式化文本给条尾的数据标签——Altair 不会替我们算
        self.assertEqual(by_metric["滚动 24 小时涨幅"]["数值"], 12.5)
        self.assertEqual(by_metric["滚动 24 小时涨幅"]["数值标签"], "+12.50%")
        self.assertEqual(by_metric["RVOL50（放量倍数）"]["数值"], 5.0)
        self.assertEqual(by_metric["RVOL50（放量倍数）"]["数值标签"], "5.00x")

    def test_unranked_candidate_is_labelled_not_blank(self):
        rows = vm.chart_rows([make_candidate("CCCUSDT", score=3)])

        self.assertEqual({row["等级"] for row in rows}, {vm.TIER_UNRANKED})

    def test_missing_numbers_still_produce_a_row(self):
        """映射不到市值/成交量是常事；缺数不该让整张图画不出来。"""
        rows = vm.chart_rows([make_candidate("AAAUSDT", change_24h_pct=None, rvol50=None)])
        change = next(row for row in rows if row["指标"] == "滚动 24 小时涨幅")

        self.assertIsNone(change["数值"])
        self.assertEqual(change["数值标签"], fmt.PLACEHOLDER)


class ChronologicalTest(unittest.TestCase):
    """顺序按**内容里的扫描时间**，不按调用方给的顺序（= 文件名顺序）。"""

    def test_reorders_when_the_file_order_disagrees_with_the_data(self):
        """harvest_history.py 回填老时段时就是这种错位：跑的时间新、数据的时间旧。

        不错位时排序是恒等变换；错位时不排，价格走势那条线会往回折。
        """
        early = make_result([make_candidate("AAAUSDT")], end_utc="2026-09-21T12:00:00+00:00")
        late = make_result([make_candidate("AAAUSDT")], end_utc="2026-10-06T17:00:00+00:00")

        self.assertEqual(
            [r.end_utc for r in vm.chronological([early, late])],
            [early.end_utc, late.end_utc],
        )
        self.assertEqual(
            [r.end_utc for r in vm.chronological([early, late])],
            [r.end_utc for r in vm.chronological([late, early])],
        )

    def test_symbol_history_rows_come_out_chronological(self):
        early = make_result(
            [make_candidate("AAAUSDT", price=1.0)], end_utc="2026-09-21T12:00:00+00:00"
        )
        late = make_result(
            [make_candidate("AAAUSDT", price=2.0)], end_utc="2026-10-06T17:00:00+00:00"
        )

        rows = vm.symbol_history_rows([early, late], "AAAUSDT")

        self.assertEqual([row["价格"] for row in rows], [1.0, 2.0])

    def test_missing_end_time_falls_back_to_the_scan_start(self):
        result = make_result([make_candidate()], end_utc=None)

        self.assertEqual(vm.chronological([result]), [result])


class ComparisonRowsTest(unittest.TestCase):
    """单币页的对照图：本币 + 同档中位数。"""

    def test_only_this_symbol_and_its_tier_median(self):
        """不再把当天所有候选摊一遍（第 29 节）——那是另一页那张图的重复。"""
        mine = make_candidate("AAAUSDT", score=3, change_24h_pct=4.0, rvol50=1.0)
        peers = [
            make_candidate("BBBUSDT", score=3, change_24h_pct=6.0, rvol50=2.0),
            make_candidate("CCCUSDT", score=3, change_24h_pct=8.0, rvol50=3.0),
            # 另一档的币不该混进来。
            make_candidate("DDDUSDT", score=5, change_24h_pct=90.0, rvol50=90.0),
        ]
        rows = vm.comparison_rows(mine, [mine, *peers])

        self.assertEqual(
            [row["交易对"] for row in rows],
            ["AAA"] * len(vm.CHART_METRICS) + [vm.PEER_ROW_LABEL] * len(vm.CHART_METRICS),
        )
        # 中位数取的是同档那三个（4/6/8 → 6，1/2/3 → 2），90 那只有多远算多远。
        by_metric = {(row["交易对"], row["指标"]): row["数值"] for row in rows}
        for _, _, title in vm.CHART_METRICS:
            self.assertEqual(by_metric[(vm.PEER_ROW_LABEL, title)], 6.0 if "涨幅" in title else 2.0)

    def test_a_tier_with_no_numbers_gets_no_median_row(self):
        """同档一个有效数字都没有时就不画基准行——不编一个数出来。"""
        mine = make_candidate("AAAUSDT", score=3, change_24h_pct=None, rvol50=None)
        rows = vm.comparison_rows(mine, [mine])

        self.assertEqual([row["交易对"] for row in rows], ["AAA"] * len(vm.CHART_METRICS))

    def test_tier_peers_are_same_tier_only(self):
        strong = make_candidate("AAAUSDT", score=5)
        watch = make_candidate("BBBUSDT", score=4)

        self.assertEqual([c.symbol for c in vm.tier_peers(strong, [strong, watch])], ["AAAUSDT"])
        self.assertEqual([c.symbol for c in vm.tier_peers(watch, [strong, watch])], ["BBBUSDT"])


class HistoryTrendRowsTest(unittest.TestCase):
    def test_one_row_per_snapshot_with_both_tiers(self):
        rows = vm.history_trend_rows(
            [
                make_result([make_candidate("AAAUSDT", score=5)]),
                make_result(
                    [make_candidate("AAAUSDT", score=5), make_candidate("BBBUSDT", score=4)]
                ),
            ]
        )

        self.assertEqual([row["强势候选"] for row in rows], [1, 1])
        self.assertEqual([row["观察候选"] for row in rows], [0, 1])

    def test_every_row_carries_a_unique_batch_key(self):
        """柱形点选靠 `批次键` 定位到具体某一批，所以它必须唯一、而且是数据自己的时间。"""
        first = make_result([make_candidate()], end_utc="2026-10-01T09:00:00+00:00")
        second = make_result([make_candidate()], end_utc="2026-10-02T09:00:00+00:00")

        rows = vm.history_trend_rows([first, second])

        keys = [row[vm.BATCH_KEY_FIELD] for row in rows]
        self.assertEqual(keys, [vm.batch_key(first), vm.batch_key(second)])
        self.assertEqual(len(set(keys)), 2)

    def test_only_the_selected_row_is_marked_as_current(self):
        """图里要能看出现在站在哪一根柱子上——只有一行是「当前」。"""
        results = [
            make_result([make_candidate()], end_utc=f"2026-10-0{day}T09:00:00+00:00")
            for day in (1, 2, 3)
        ]

        rows = vm.history_trend_rows(results, active_index=1)

        marks = [row[vm.BATCH_ACTIVE_FIELD] for row in rows]
        self.assertEqual(marks.count(vm.BATCH_ACTIVE_VALUE), 1)
        self.assertEqual(marks[1], vm.BATCH_ACTIVE_VALUE)

    def test_without_a_selection_nothing_is_marked(self):
        """选中的是哪一批认不出来时，图照画，只是没有记号。"""
        rows = vm.history_trend_rows(
            [make_result([make_candidate()])], active_index=None
        )

        self.assertNotIn(vm.BATCH_ACTIVE_VALUE, [row[vm.BATCH_ACTIVE_FIELD] for row in rows])

    def test_the_active_row_follows_the_sorted_order(self):
        """`active_index` 数的是**排好序之后**的位置，和调用方给的那一份对齐。"""
        later = make_result([make_candidate()], end_utc="2026-10-03T09:00:00+00:00")
        earlier = make_result([make_candidate()], end_utc="2026-10-01T09:00:00+00:00")

        rows = vm.history_trend_rows([later, earlier], active_index=0)

        self.assertEqual(rows[0][vm.BATCH_ACTIVE_FIELD], vm.BATCH_ACTIVE_VALUE)
        self.assertEqual(rows[0][vm.BATCH_KEY_FIELD], vm.batch_key(earlier))

    def test_batch_key_falls_back_to_the_scan_start(self):
        result = make_result([make_candidate()], end_utc=None)

        self.assertEqual(vm.batch_key(result), result.scan_started_utc)

    def test_both_time_labels_are_local_and_carry_no_zone_marker(self):
        """横轴和 tooltip 都按本地时区（第 21 节），且不印时区（第 27 节）。"""
        result = make_result([make_candidate("AAAUSDT")])
        row = vm.history_trend_rows([result])[0]
        expected = fmt.format_local(result.end_utc or result.scan_started_utc)

        self.assertEqual(row["快照时间"], expected)
        self.assertEqual(row["时间详情"], expected)
        for marker in ("UTC", "CST", "+08"):
            self.assertNotIn(marker, row["时间详情"])


class TierIconTest(unittest.TestCase):
    """等级图标：子菜单和候选表最左列**共用同一个函数**，所以两处永远是同一个样子。"""

    def test_each_tier_gets_its_own_glyph(self):
        strong = vm.tier_icon(make_candidate("AAAUSDT", score=5))
        watch = vm.tier_icon(make_candidate("BBBUSDT", score=4))

        self.assertNotEqual(strong, watch)

    def test_the_submenu_and_the_table_column_read_the_same_source(self):
        """同一个 `tier_icon`：子菜单按钮的 icon 就是表格格子里那个字符串。"""
        items = vm.candidate_menu_items(make_result([make_candidate("AAAUSDT", score=5)]))

        self.assertEqual(items, [("AAAUSDT", vm.tier_icon(make_candidate("AAAUSDT", score=5)))])

    def test_an_unranked_coin_gets_the_fallback(self):
        self.assertEqual(
            vm.tier_icon(make_candidate("CCCUSDT", score=3)), vm.TIER_ICON_FALLBACK
        )

    def test_icons_use_the_same_material_syntax_as_the_picks(self):
        """和切换按钮/候选表最左列同一套写法：`:material/...:`。中间试过 emoji 圆点，
        用户反馈图标变了样。"""
        for candidate in (
            make_candidate("AAAUSDT", score=5),
            make_candidate("BBBUSDT", score=4),
            make_candidate("CCCUSDT", score=3),
        ):
            icon = vm.tier_icon(candidate)
            self.assertTrue(icon.startswith(":material/") and icon.endswith(":"), icon)

    def test_every_tier_that_has_a_chart_colour_has_an_icon(self):
        """图例有几档，图标就得有几档——不然表格里会出现「没有对应颜色」的等级。"""
        chart_tiers = set(vm.TIER_CHART_COLORS) - {vm.TIER_UNRANKED}

        self.assertTrue(chart_tiers)
        self.assertTrue(chart_tiers.issubset(set(vm.TIER_ICONS)))


class ClickedRowTest(unittest.TestCase):
    """候选表最左列那个图标按钮点了哪一行。事件对象可能是对象、dict 或什么都没有。"""

    def test_reads_the_row_from_an_object(self):
        self.assertEqual(vm.clicked_row(ButtonClick(row=3)), 3)

    def test_reads_the_row_from_a_plain_dict(self):
        self.assertEqual(vm.clicked_row({"row": 2, "label": "x"}), 2)

    def test_nothing_clicked_is_none(self):
        for value in (None, {}, {"label": "x"}, ButtonClick(row=None)):
            self.assertIsNone(vm.clicked_row(value), value)

    def test_a_non_numeric_row_is_ignored(self):
        self.assertIsNone(vm.clicked_row({"row": "第三行"}))


class SelectedBatchKeyTest(unittest.TestCase):
    """柱状图的点选事件：只认 `批次键`，结构变了几层都能捞出来。"""

    def test_finds_the_key_next_to_the_selection_name(self):
        event = SimpleNamespace(selection={"batch_pick": [{vm.BATCH_KEY_FIELD: "abc"}]})

        self.assertEqual(vm.selected_batch_key(event), "abc")

    def test_finds_the_key_when_the_payload_is_nested(self):
        event = {"selection": {"batch_pick": {"points": [{vm.BATCH_KEY_FIELD: "xyz"}]}}}

        self.assertEqual(vm.selected_batch_key(event), "xyz")

    def test_nothing_selected_is_none(self):
        for event in (None, {}, {"selection": {"batch_pick": []}}, {"selection": {}}):
            self.assertIsNone(vm.selected_batch_key(event), event)

    def test_an_unrelated_field_is_not_mistaken_for_the_key(self):
        event = {"selection": {"batch_pick": [{"快照时间": "10-09 16:24"}]}}

        self.assertIsNone(vm.selected_batch_key(event))


class HistoryStatsTest(unittest.TestCase):
    def setUp(self):
        self.first = make_result(
            [make_candidate("AAAUSDT"), make_candidate("BBBUSDT", score=4)],
            end_utc="2026-10-01T09:00:00+00:00",
        )
        self.second = make_result(
            [make_candidate("AAAUSDT")], end_utc="2026-10-02T09:00:00+00:00"
        )

    def test_top_symbols_rank_by_how_many_snapshots_carried_them(self):
        self.assertEqual(vm.top_symbols([self.first, self.second]), [("AAAUSDT", 2), ("BBBUSDT", 1)])

    def test_top_symbols_respect_the_limit(self):
        self.assertEqual(len(vm.top_symbols([self.first, self.second], limit=1)), 1)

    def test_stat_lines_summarize_the_corpus(self):
        lines = vm.history_stat_lines([self.second, self.first])  # 顺序反过来也该排好

        self.assertIn("共 2 份历史快照", lines[0])
        self.assertIn(fmt.format_local("2026-10-01T09:00:00+00:00"), lines[0])
        self.assertIn(fmt.format_local("2026-10-02T09:00:00+00:00"), lines[0])
        self.assertIn("累计候选 3", " ".join(lines))
        self.assertIn("每轮平均 1.5", " ".join(lines))
        # 第 48 节起「强势 / 观察」数量不写了：候选数量图本身就是两档堆叠。
        self.assertNotIn("强势", " ".join(lines))
        # 第 54 节：上榜最多的币只显示资产代码，不带计价币后缀。
        self.assertIn("AAA×2", lines[-1])

    def test_no_snapshots_says_so_instead_of_dividing_by_zero(self):
        self.assertEqual(vm.history_stat_lines([]), ("还没有历史快照。",))


class SymbolHistoryRowsTest(unittest.TestCase):
    def test_snapshots_without_the_symbol_are_skipped_not_zero_filled(self):
        """没被扫出来的那几轮不占位。补 0 会把「这轮没扫到」画成「价格跌到 0」。"""
        rows = vm.symbol_history_rows(
            [
                make_result([make_candidate("AAAUSDT", price=1.0)]),
                make_result([make_candidate("ZZZUSDT", price=9.0)]),
                make_result([make_candidate("AAAUSDT", price=2.0)]),
            ],
            "AAAUSDT",
        )

        self.assertEqual([row["价格"] for row in rows], [1.0, 2.0])

    def test_scan_counts_agree_with_the_top_symbols_ranking(self):
        """候选表那列「扫描出现次数」和「上榜最多」必须是同一套数（第 42 节）。

        两个函数各数一遍、算法悄悄分叉的话，同一只币在表格里是 5 次、在侧边栏是 4 次，
        没人解释得清。
        """
        results = [
            make_result([make_candidate("AAAUSDT"), make_candidate("BBBUSDT")]),
            make_result([make_candidate("AAAUSDT")]),
        ]

        counts = vm.symbol_scan_counts(results)

        self.assertEqual(counts["AAAUSDT"], 2)
        self.assertEqual(counts["BBBUSDT"], 1)
        self.assertEqual(vm.top_symbols(results), [("AAAUSDT", 2), ("BBBUSDT", 1)])

    def test_history_rows_carry_the_numbers_the_detail_table_shows(self):
        """详情页那张表用的字段：完整时间 + 价格 + 当时的涨幅 / 放量 + 等级。"""
        result = make_result(
            [make_candidate("AAAUSDT", price=1.5)], end_utc="2026-10-06T09:00:00+00:00"
        )
        rows = vm.symbol_history_table_rows(vm.symbol_history_rows([result], "AAAUSDT"))

        self.assertEqual(
            list(rows[0].keys()),
            ["扫描时间", "价格", "滚动24h涨幅", "RVOL50", "候选等级"],
        )
        self.assertEqual(rows[0]["扫描时间"], fmt.format_local("2026-10-06T09:00:00+00:00"))
        self.assertEqual(rows[0]["价格"], fmt.format_price(1.5))

    def test_history_note_is_none_once_a_trend_is_drawable(self):
        self.assertIn("画不出走势", vm.symbol_history_note(0))
        self.assertIn("画不出走势", vm.symbol_history_note(1))
        self.assertIsNone(vm.symbol_history_note(2))


class TierChartColoursTest(unittest.TestCase):
    def test_every_tier_has_its_own_colour(self):
        """图表按等级上色，三档必须各有各的颜色，而且顺序固定（图例按这个顺序画）。"""
        self.assertEqual(
            list(vm.TIER_CHART_COLORS),
            [settings.TIER_STRONG, settings.TIER_WATCH, vm.TIER_UNRANKED],
        )
        self.assertEqual(len(set(vm.TIER_CHART_COLORS.values())), 3)

    def test_colours_are_mid_tone_hex(self):
        """不能用「浅色主题下才看得见」的色值：深色主题下那些会糊成一团。"""
        for tier, value in vm.TIER_CHART_COLORS.items():
            self.assertRegex(value, r"^#[0-9a-fA-F]{6}$", tier)


class EntryPlanRowsTest(unittest.TestCase):
    """入场计划的表格行与说明文案（docs 34）。"""

    def test_rows_follow_the_ladder(self):
        plan = plan_service.plan_entry("AAAUSDT", 100.0)

        rows = vm.entry_plan_rows(plan)

        self.assertEqual([row["档位"] for row in rows], ["市价", "挂 -3%", "挂 -5%"])
        self.assertTrue(all(row["金额"].startswith("$") for row in rows))
        self.assertTrue(all(row["数量"] != fmt.PLACEHOLDER for row in rows))

    def test_caption_names_the_binding_constraint(self):
        plan = plan_service.plan_entry("AAAUSDT", 100.0, max_position_pct=1.0)

        self.assertIn("单币上限", vm.entry_plan_caption(plan))

    def test_source_note_says_the_levels_are_not_live_prices(self):
        plan = plan_service.plan_entry("AAAUSDT", 100.0)

        note = vm.entry_plan_source_note(plan, "2026-10-09T08:00:00+00:00")

        self.assertIn("不是实时价", note)
        self.assertIn("数据截止", note)

    def test_assumptions_are_stated_not_hidden(self):
        """参数是起点假设这件事必须写在界面上，不能只留在代码里。"""
        self.assertIn("没有调优过", vm.entry_plan_assumptions())
