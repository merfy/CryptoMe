import unittest

from projects.momentum_scanner.clients.coingecko import SymbolMapper
from projects.momentum_scanner.services import mapping_service as ms


def coins_list(*entries):
    """entries: (id, symbol, name)"""
    return [{"id": i, "symbol": s, "name": n} for i, s, n in entries]


def mapper_of(*entries) -> SymbolMapper:
    return SymbolMapper.from_coins(coins_list(*entries))


class PickBinanceMatchTest(unittest.TestCase):
    def test_picks_the_only_candidate_listed_on_binance(self):
        bases = {"cardano": "ADA", "binance-peg-cardano": "ADA"}
        self.assertIsNone(
            ms.pick_binance_match("ADA", ("cardano", "binance-peg-cardano"), bases)
        )

    def test_ignores_candidates_that_are_not_on_binance(self):
        bases = {"cardano": "ADA", "ada-the-dog": "ADA"}
        hits = ms.pick_binance_match("ADA", ("cardano", "dear-algorithm"), {"cardano": "ADA"})
        self.assertEqual(hits, "cardano")

    def test_no_hit_and_no_candidates_both_return_none(self):
        self.assertIsNone(ms.pick_binance_match("ADA", ("solo",), {}))
        self.assertIsNone(ms.pick_binance_match("ADA", (), {"solo": "ADA"}))

    def test_symbol_compare_is_case_insensitive(self):
        self.assertEqual(ms.pick_binance_match("ada", ("cardano",), {"cardano": "ada"}), "cardano")


class ResolveSymbolMapTest(unittest.TestCase):
    def test_unique_symbol_needs_no_extra_request(self):
        mapper = mapper_of(("gitcoin", "gtc", "Gitcoin"))
        calls = []

        report = ms.resolve_symbol_map(
            mapper, ["GTC"], fetch_binance_bases=lambda ids: calls.append(list(ids)) or {}
        )

        self.assertEqual(report.resolved, {"GTC": "gitcoin"})
        self.assertEqual(report.unique, 1)
        self.assertEqual(calls, [])  # 没有撞名就不该多打一次请求

    def test_ambiguous_symbol_is_self_certified_by_binance_listing(self):
        mapper = mapper_of(
            ("cardano", "ada", "Cardano"),
            ("binance-peg-cardano", "ada", "Binance-Peg Cardano"),
            ("ada-the-dog", "ada", "Ada the Dog"),
        )

        def fetch(ids):
            self.assertCountEqual(ids, ["cardano", "binance-peg-cardano", "ada-the-dog"])
            return {"cardano": "ADA"}  # 另外两个没在 Binance 挂 ADA/USDT

        report = ms.resolve_symbol_map(mapper, ["ADA"], fetch_binance_bases=fetch)

        self.assertEqual(report.resolved, {"ADA": "cardano"})
        self.assertEqual(report.by_binance, 1)
        self.assertEqual(report.ambiguous, [])

    def test_prices_being_equal_is_not_enough(self):
        """两个候选都在 Binance 挂 ADA/USDT 时不能二选一，只能标未知。"""
        mapper = mapper_of(("cardano", "ada", "Cardano"), ("other-ada", "ada", "Other ADA"))
        report = ms.resolve_symbol_map(
            mapper, ["ADA"], fetch_binance_bases=lambda ids: {"cardano": "ADA", "other-ada": "ADA"}
        )

        self.assertEqual(report.resolved, {})
        self.assertEqual(report.ambiguous, ["ADA"])

    def test_unknown_symbol_is_reported_as_missing(self):
        mapper = mapper_of(("bitcoin", "btc", "Bitcoin"))
        report = ms.resolve_symbol_map(mapper, ["BEAMX"], fetch_binance_bases=lambda ids: {})

        self.assertEqual(report.missing, ["BEAMX"])
        self.assertEqual(report.resolved, {})
        self.assertEqual(report.by_binance, 0)

    def test_fetcher_failure_leaves_ambiguous_symbols_unresolved(self):
        mapper = mapper_of(("a", "ada", "A"), ("b", "ada", "B"))
        report = ms.resolve_symbol_map(mapper, ["ADA"], fetch_binance_bases=lambda ids: {})

        self.assertEqual(report.ambiguous, ["ADA"])

    def test_duplicate_assets_are_resolved_once(self):
        mapper = mapper_of(("cardano", "ada", "Cardano"), ("other", "ada", "Other"))
        seen = []

        def fetch(ids):
            seen.append(list(ids))
            return {"cardano": "ADA"}

        report = ms.resolve_symbol_map(
            mapper, ["ADA", "ADA", "ADAUSDT"], fetch_binance_bases=fetch
        )

        self.assertEqual(report.resolved, {"ADA": "cardano"})
        self.assertEqual(len(seen), 1)
        self.assertEqual(len(seen[0]), 2)

    def test_candidates_from_all_ambiguous_assets_go_in_one_request(self):
        mapper = mapper_of(
            ("cardano", "ada", "Cardano"),
            ("peg", "ada", "Peg"),
            ("gitcoin", "gtc", "Gitcoin"),
            ("other-gtc", "gtc", "Other GTC"),
        )
        batches = []

        def fetch(ids):
            batches.append(sorted(ids))
            return {"cardano": "ADA", "gitcoin": "GTC"}

        report = ms.resolve_symbol_map(mapper, ["ADA", "GTC"], fetch_binance_bases=fetch)

        self.assertEqual(len(batches), 1)
        self.assertEqual(batches[0], ["cardano", "gitcoin", "other-gtc", "peg"])
        self.assertEqual(report.resolved, {"ADA": "cardano", "GTC": "gitcoin"})
        self.assertEqual(report.by_binance, 2)


class DescribeTest(unittest.TestCase):
    def test_reports_each_path(self):
        report = ms.ResolveReport(
            resolved={"A": "a"}, unique=1, by_binance=2, ambiguous=["X"], missing=["Y"]
        )
        text = ms.describe(report)
        self.assertIn("唯一 1", text)
        self.assertIn("自证 2", text)
        self.assertIn("X", text)
        self.assertIn("Y", text)


class TokenizedAssetFilterTest(unittest.TestCase):
    """代币化股票身份确定，但不进候选池（docs 01 第 19.4 节）。"""

    def test_unique_tokenized_is_moved_out_of_the_pool(self):
        mapper = mapper_of(
            ("aaoib", "aaoib", "Applied Optoelectronics (bStocks Tokenized Stock)"),
        )
        report = ms.resolve_symbol_map(
            mapper, ["AAOIB"], fetch_binance_bases=lambda ids: {}
        )

        self.assertEqual(report.resolved, {})
        self.assertEqual(report.tokenized, {"AAOIB": "aaoib"})
        self.assertEqual(report.unique, 0)
        self.assertEqual(report.ambiguous, [])
        self.assertEqual(report.missing, [])

    def test_tokenized_self_certified_by_binance_is_also_moved_out(self):
        mapper = mapper_of(
            ("conflux-token", "cfx", "Conflux"),
            ("cf-industries-xstock", "cfx", "CF Industries (xStock)"),
        )
        report = ms.resolve_symbol_map(
            mapper,
            ["CFX"],
            fetch_binance_bases=lambda ids: {"cf-industries-xstock": "CFX"},
        )

        self.assertEqual(report.resolved, {})
        self.assertEqual(report.tokenized, {"CFX": "cf-industries-xstock"})
        self.assertEqual(report.by_binance, 0)

    def test_the_real_coin_behind_the_same_symbol_is_kept(self):
        mapper = mapper_of(
            ("conflux-token", "cfx", "Conflux"),
            ("cf-industries-xstock", "cfx", "CF Industries (xStock)"),
        )
        report = ms.resolve_symbol_map(
            mapper, ["CFX"], fetch_binance_bases=lambda ids: {"conflux-token": "CFX"}
        )

        self.assertEqual(report.resolved, {"CFX": "conflux-token"})
        self.assertEqual(report.tokenized, {})
        self.assertEqual(report.by_binance, 1)

    def test_every_asset_lands_in_exactly_one_bucket(self):
        mapper = mapper_of(
            ("bitcoin", "btc", "Bitcoin"),
            ("aaoib", "aaoib", "Applied Optoelectronics (bStocks Tokenized Stock)"),
        )
        report = ms.resolve_symbol_map(
            mapper, ["BTC", "AAOIB", "NOPE"], fetch_binance_bases=lambda ids: {}
        )

        self.assertEqual(
            len(report.resolved) + len(report.tokenized) + len(report.missing), 3
        )

    def test_describe_mentions_the_exclusion(self):
        report = ms.ResolveReport(tokenized={"AAOIB": "aaoib"})
        self.assertIn("代币化股票剔除 1", ms.describe(report))


if __name__ == "__main__":
    unittest.main()
