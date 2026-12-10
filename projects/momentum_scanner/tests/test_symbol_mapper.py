import unittest
from unittest import mock

from projects.momentum_scanner.clients.coingecko import (
    STATUS_AMBIGUOUS,
    STATUS_MISSING,
    STATUS_UNIQUE,
    CoinGeckoClient,
    MarketData,
    SymbolMapper,
)
from projects.momentum_scanner.tests.helpers import coins_list

COINS = coins_list(
    [
        ("0g", "0g", "Zero Gravity"),
        ("og-fan-token", "og", "OG Fan Token"),
        ("moonriver", "movr", "Moonriver"),
        ("layerzero", "zro", "LayerZero"),
        ("quant-network", "qnt", "Quant"),
        ("usd-coin", "usdc", "USDC"),
    ]
)


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.mapper = SymbolMapper.from_coins(COINS)

    def test_exact_symbol_match(self):
        self.assertEqual(self.mapper.resolve("MOVR").coingecko_id, "moonriver")
        self.assertEqual(self.mapper.resolve("movr").coingecko_id, "moonriver")

    def test_zero_g_is_not_og(self):
        # 视频里作者把 0G 念成 OG，两者涨跌完全相反，是最典型的一类映射事故。
        zero_g = self.mapper.resolve("0G")
        og = self.mapper.resolve("OG")
        self.assertEqual(zero_g.status, STATUS_UNIQUE)
        self.assertEqual(zero_g.coingecko_id, "0g")
        self.assertEqual(og.coingecko_id, "og-fan-token")
        self.assertNotEqual(zero_g.coingecko_id, og.coingecko_id)

    def test_unknown_symbol_is_missing(self):
        resolution = self.mapper.resolve("NOTACOIN")
        self.assertEqual(resolution.status, STATUS_MISSING)
        self.assertIsNone(resolution.coingecko_id)

    def test_ambiguous_symbol_is_not_guessed(self):
        mapper = SymbolMapper.from_coins(
            coins_list([("a-one", "abc", "A One"), ("abc-two", "abc", "ABC Two")])
        )
        resolution = mapper.resolve("ABC")
        self.assertEqual(resolution.status, STATUS_AMBIGUOUS)
        self.assertIsNone(resolution.coingecko_id)
        self.assertEqual(resolution.candidates, ("a-one", "abc-two"))

    def test_result_is_cached(self):
        first = self.mapper.resolve("QNT")
        self.assertIs(self.mapper.resolve("QNT"), first)

    def test_resolve_many_deduplicates(self):
        resolved = self.mapper.resolve_many(["MOVR", "movr", "ZRO"])
        self.assertEqual(set(resolved), {"MOVR", "ZRO"})

    def test_empty_list_is_safe(self):
        mapper = SymbolMapper.from_coins([])
        self.assertEqual(mapper.resolve("BTC").status, STATUS_MISSING)


class MarketsTest(unittest.TestCase):
    def test_coingecko_client_batches_and_parses(self):
        calls = []

        def fake_fetch(url, params, timeout, proxy):
            calls.append(params)
            return [
                {
                    "id": "moonriver",
                    "name": "Moonriver",
                    "symbol": "movr",
                    "market_cap": 22_800_000,
                    "total_volume": 21_200_000,
                    "current_price": 1.844,
                }
            ]

        client = CoinGeckoClient(fetch=fake_fetch, min_interval=0)
        markets = client.markets(["moonriver"])
        self.assertEqual(markets["moonriver"].market_cap_usd, 22_800_000.0)
        self.assertEqual(markets["moonriver"].name, "Moonriver")
        self.assertEqual(calls[0]["vs_currency"], "usd")

    def test_market_data_accepts_missing_numbers(self):
        data = MarketData(
            coingecko_id="x", name="X", symbol="X", market_cap_usd=None,
            total_volume_usd=None, price_usd=None,
        )
        self.assertIsNone(data.market_cap_usd)


TOKENIZED_COINS = coins_list(
    [
        ("apple-bstocks-tokenized-stock", "aaplb", "Apple (bStocks Tokenized Stock)"),
        ("tesla-bstocks-tokenized-stock", "tslab", "Tesla (bStocks Tokenized Stock)"),
        ("conflux-token", "cfx", "Conflux"),
        ("cf-industries-xstock", "cfx", "CF Industries (xStock)"),
        ("ondo-finance", "ondo", "Ondo"),
        ("ondo-tokenized-assets", "ondo", "Ondo Tokenized Assets"),
    ]
)


class TokenizedAssetTest(unittest.TestCase):
    """代币化股票必须在**已自证身份的 coin id** 上判定，不能按符号判定。"""

    def setUp(self):
        self.mapper = SymbolMapper.from_coins(TOKENIZED_COINS)

    def test_bstocks_are_tokenized(self):
        self.assertTrue(self.mapper.is_tokenized_asset("apple-bstocks-tokenized-stock"))
        self.assertTrue(self.mapper.is_tokenized_asset("tesla-bstocks-tokenized-stock"))

    def test_real_coins_are_not_tokenized(self):
        self.assertFalse(self.mapper.is_tokenized_asset("conflux-token"))
        self.assertFalse(self.mapper.is_tokenized_asset("ondo-finance"))

    def test_same_symbol_can_be_both(self):
        # CFX 这个符号同时挂在 Conflux 和 CF Industries 的代币化股票上，
        # 所以过滤只能作用在 coin id 上——按符号过滤会把 Conflux 一起误杀。
        self.assertFalse(self.mapper.is_tokenized_asset("conflux-token"))
        self.assertTrue(self.mapper.is_tokenized_asset("cf-industries-xstock"))

    def test_unknown_id_is_not_tokenized(self):
        self.assertFalse(self.mapper.is_tokenized_asset("no-such-coin"))
        self.assertEqual(self.mapper.name_of("no-such-coin"), "")
        self.assertEqual(self.mapper.name_of("conflux-token"), "Conflux")


class AuthHeaderTest(unittest.TestCase):
    """2026-10-09 实测：Demo Key 只能走请求头，放进 query 会被判 401。"""

    def test_api_key_goes_to_header_not_query(self):
        with mock.patch("projects.momentum_scanner.clients.coingecko.get_json", return_value=[]) as get_json:
            CoinGeckoClient(api_key="CG-test", min_interval=0).coins_list()

        _, params = get_json.call_args.args
        self.assertEqual(
            get_json.call_args.kwargs["headers"], {"x-cg-demo-api-key": "CG-test"}
        )
        self.assertNotIn("x_cg_demo_api_key", params or {})

    def test_no_key_means_no_auth_header(self):
        with mock.patch("projects.momentum_scanner.clients.coingecko.get_json", return_value=[]) as get_json:
            CoinGeckoClient(min_interval=0).coins_list()

        self.assertEqual(get_json.call_args.kwargs["headers"], {})


if __name__ == "__main__":
    unittest.main()
