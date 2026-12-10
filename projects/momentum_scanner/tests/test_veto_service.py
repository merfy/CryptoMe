import unittest

from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services import veto_service as vs


def by_code(hits, code):
    return next(h for h in hits if h.code == code)


class UnlockTest(unittest.TestCase):
    def test_unknown_without_data(self):
        hit = by_code(vs.run_all(vs.VetoContext()), settings.VETO_UNLOCK)
        self.assertEqual(hit.status, vs.STATUS_UNKNOWN)

    def test_seven_day_threshold(self):
        ctx = vs.VetoContext(unlock_7d_pct_of_float=5.0, unlock_30d_pct_of_float=0.0)
        self.assertEqual(by_code(vs.run_all(ctx), settings.VETO_UNLOCK).status, vs.STATUS_TRIGGERED)

    def test_thirty_day_threshold(self):
        ctx = vs.VetoContext(unlock_7d_pct_of_float=0.0, unlock_30d_pct_of_float=10.0)
        self.assertEqual(by_code(vs.run_all(ctx), settings.VETO_UNLOCK).status, vs.STATUS_TRIGGERED)

    def test_passes_below_thresholds(self):
        ctx = vs.VetoContext(unlock_7d_pct_of_float=1.0, unlock_30d_pct_of_float=4.0)
        self.assertEqual(by_code(vs.run_all(ctx), settings.VETO_UNLOCK).status, vs.STATUS_PASSED)


class VolumeQualityTest(unittest.TestCase):
    def test_unknown_without_data(self):
        self.assertEqual(
            by_code(vs.run_all(vs.VetoContext()), settings.VETO_VOLUME_QUALITY).status,
            vs.STATUS_UNKNOWN,
        )

    def test_low_trusted_share_triggers(self):
        ctx = vs.VetoContext(trusted_volume_share=0.34)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_VOLUME_QUALITY).status, vs.STATUS_TRIGGERED
        )

    def test_trusted_share_at_threshold_passes(self):
        ctx = vs.VetoContext(trusted_volume_share=0.35)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_VOLUME_QUALITY).status, vs.STATUS_PASSED
        )

    def test_low_quality_share_is_checked_on_its_own(self):
        # 只给低质量占比时，只查 50% 这条，不去反推可信占比。
        ctx = vs.VetoContext(low_quality_volume_share=0.50)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_VOLUME_QUALITY).status, vs.STATUS_TRIGGERED
        )
        below = vs.VetoContext(low_quality_volume_share=0.49)
        self.assertEqual(
            by_code(vs.run_all(below), settings.VETO_VOLUME_QUALITY).status, vs.STATUS_PASSED
        )

    def test_metrics_do_not_contradict_each_other(self):
        # 可信 40% / 低质量 60%：按源材料两条口径的字面值，第二条命中。
        # 关键是不要用其中一个反推另一个，否则阈值会互相打架。
        ctx = vs.VetoContext(trusted_volume_share=0.40, low_quality_volume_share=0.60)
        hit = by_code(vs.run_all(ctx), settings.VETO_VOLUME_QUALITY)
        self.assertEqual(hit.status, vs.STATUS_TRIGGERED)
        self.assertIn("低质量", hit.detail)


class LiquidityTest(unittest.TestCase):
    def test_unknown_without_data(self):
        self.assertEqual(
            by_code(vs.run_all(vs.VetoContext()), settings.VETO_LIQUIDITY).status,
            vs.STATUS_UNKNOWN,
        )

    def test_wide_spread_triggers(self):
        ctx = vs.VetoContext(bid_ask_spread_pct=0.006)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_LIQUIDITY).status, vs.STATUS_TRIGGERED
        )

    def test_slippage_triggers(self):
        ctx = vs.VetoContext(planned_slippage_pct=0.02)
        hit = by_code(vs.run_all(ctx), settings.VETO_LIQUIDITY)
        self.assertEqual(hit.status, vs.STATUS_TRIGGERED)
        self.assertIn("滑点", hit.detail)

    def test_book_too_thin_triggers_even_without_numbers(self):
        ctx = vs.VetoContext(book_too_thin=True)
        hit = by_code(vs.run_all(ctx), settings.VETO_LIQUIDITY)
        self.assertEqual(hit.status, vs.STATUS_TRIGGERED)
        self.assertIn("吃不下", hit.detail)

    def test_normal_book_passes(self):
        ctx = vs.VetoContext(bid_ask_spread_pct=0.001, planned_slippage_pct=0.002)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_LIQUIDITY).status, vs.STATUS_PASSED
        )


class DistributionTest(unittest.TestCase):
    def test_unknown_without_history(self):
        self.assertEqual(
            by_code(vs.run_all(vs.VetoContext()), settings.VETO_DISTRIBUTION).status,
            vs.STATUS_UNKNOWN,
        )

    def test_single_signal_is_not_enough(self):
        ctx = vs.VetoContext(
            distribution_data_available=True, distribution_signals=["上影"]
        )
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_DISTRIBUTION).status, vs.STATUS_PASSED
        )

    def test_two_signals_trigger(self):
        ctx = vs.VetoContext(
            distribution_data_available=True, distribution_signals=["上影", "假突破"]
        )
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_DISTRIBUTION).status, vs.STATUS_TRIGGERED
        )


class LeverageTest(unittest.TestCase):
    def test_requires_both_conditions(self):
        only_oi = vs.VetoContext(oi_change_24h_pct=80.0, funding_8h_pct=0.01)
        self.assertEqual(
            by_code(vs.run_all(only_oi), settings.VETO_LEVERAGE).status, vs.STATUS_PASSED
        )

    def test_both_conditions_trigger(self):
        ctx = vs.VetoContext(oi_change_24h_pct=60.0, funding_8h_pct=0.12)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_LEVERAGE).status, vs.STATUS_TRIGGERED
        )

    def test_unknown_without_futures_data(self):
        self.assertEqual(
            by_code(vs.run_all(vs.VetoContext()), settings.VETO_LEVERAGE).status,
            vs.STATUS_UNKNOWN,
        )


class SecurityTest(unittest.TestCase):
    def test_unknown_when_source_not_connected(self):
        self.assertEqual(
            by_code(vs.run_all(vs.VetoContext()), settings.VETO_SECURITY).status,
            vs.STATUS_UNKNOWN,
        )

    def test_clear_when_no_events(self):
        ctx = vs.VetoContext(unresolved_security_events=[])
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_SECURITY).status, vs.STATUS_PASSED
        )

    def test_event_triggers(self):
        ctx = vs.VetoContext(unresolved_security_events=["私钥泄漏"])
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_SECURITY).status, vs.STATUS_TRIGGERED
        )


class RumorStructureTest(unittest.TestCase):
    def test_c_grade_alone_does_not_veto(self):
        ctx = vs.VetoContext(catalyst_level="C", abnormal_structure_count=1)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_RUMOR_STRUCTURE).status, vs.STATUS_PASSED
        )

    def test_c_grade_with_two_structures_triggers(self):
        ctx = vs.VetoContext(catalyst_level="C", abnormal_structure_count=2)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_RUMOR_STRUCTURE).status, vs.STATUS_TRIGGERED
        )

    def test_a_grade_never_triggers(self):
        ctx = vs.VetoContext(catalyst_level="A", abnormal_structure_count=5)
        self.assertEqual(
            by_code(vs.run_all(ctx), settings.VETO_RUMOR_STRUCTURE).status, vs.STATUS_PASSED
        )


class DataQualityTest(unittest.TestCase):
    def test_ok_by_default(self):
        self.assertEqual(
            by_code(vs.run_all(vs.VetoContext()), settings.VETO_DATA_QUALITY).status,
            vs.STATUS_PASSED,
        )

    def test_missing_fields_trigger(self):
        ctx = vs.VetoContext(data_quality_ok=False, missing_fields=["CoinGecko 映射"])
        hit = by_code(vs.run_all(ctx), settings.VETO_DATA_QUALITY)
        self.assertEqual(hit.status, vs.STATUS_TRIGGERED)
        self.assertIn("CoinGecko", hit.detail)


class OutputContractTest(unittest.TestCase):
    def test_all_eight_rules_always_produce_a_hit(self):
        hits = vs.run_all(vs.VetoContext())
        self.assertEqual(len(hits), 8)
        self.assertEqual(len({h.code for h in hits}), 8)

    def test_codes_are_exported_for_backtesting(self):
        codes = {h.code for h in vs.run_all(vs.VetoContext())}
        self.assertEqual(
            codes,
            {
                "VETO_UNLOCK",
                "VETO_VOLUME_QUALITY",
                "VETO_LIQUIDITY",
                "VETO_DISTRIBUTION",
                "VETO_LEVERAGE",
                "VETO_SECURITY",
                "VETO_RUMOR_STRUCTURE",
                "VETO_DATA_QUALITY",
            },
        )

    def test_data_gap_is_unknown_not_passed(self):
        hits = vs.run_all(vs.VetoContext())
        partition = vs.partition(hits)
        self.assertEqual(len(partition[vs.STATUS_UNKNOWN]), 7)
        self.assertEqual(vs.triggered_codes(hits), [])


class AdvisoryTest(unittest.TestCase):
    """VETO_DISTRIBUTION 已降级成观察项：照常统计，但不算否决结论。"""

    def hits(self):
        return [
            vs.VetoHit(settings.VETO_DISTRIBUTION, vs.STATUS_TRIGGERED, "命中 2 项"),
            vs.VetoHit(settings.VETO_LIQUIDITY, vs.STATUS_TRIGGERED, "价差超阈值"),
            vs.VetoHit(settings.VETO_UNLOCK, vs.STATUS_PASSED, "无解锁"),
        ]

    def test_distribution_is_advisory(self):
        self.assertTrue(vs.is_advisory(settings.VETO_DISTRIBUTION))
        self.assertFalse(vs.is_advisory(settings.VETO_LIQUIDITY))

    def test_advisory_and_blocking_split(self):
        hits = self.hits()
        # triggered_codes 仍然返回全部命中——快照和回测都靠它统计
        self.assertEqual(
            vs.triggered_codes(hits),
            [settings.VETO_DISTRIBUTION, settings.VETO_LIQUIDITY],
        )
        self.assertEqual(vs.advisory_codes(hits), [settings.VETO_DISTRIBUTION])
        self.assertEqual(vs.blocking_codes(hits), [settings.VETO_LIQUIDITY])

    def test_only_advisory_hits_means_no_blocking_code(self):
        hits = [vs.VetoHit(settings.VETO_DISTRIBUTION, vs.STATUS_TRIGGERED, "命中 2 项")]
        self.assertEqual(vs.blocking_codes(hits), [])


if __name__ == "__main__":
    unittest.main()
