"""扫描编排：粗筛 → 精算 → 打分 → 一票否决 → 结果。

两段式扫描是性能关键：全市场 400+ 个交易对只做一次 ticker 请求粗筛，
之后只对粗筛通过的少数币拉 K 线（见 docs/01-动量扫描器.md 第 10 节）。
"""

from __future__ import annotations

import time
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Mapping, Sequence

from projects.momentum_scanner.clients.binance import BinanceClient, Candle, parse_candles, top_of_book
from projects.momentum_scanner.clients.binance_futures import BinanceFuturesClient, LeverageSnapshot
from projects.momentum_scanner.clients.coingecko import (
    CoinGeckoClient,
    MarketData,
    SymbolMapper,
)
from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services import mapping_service, market_service, scoring_service, veto_service
from projects.momentum_scanner.services.market_service import InsufficientHistory
from projects.momentum_scanner.services.scoring_service import ConditionResult
from projects.momentum_scanner.services.veto_service import VetoContext, VetoEnricher, VetoHit

# 合约杠杆数据的并发取数。每个币 2 个请求，单独一个并发度是为了不和粗筛互相牵制。
LEVERAGE_WORKERS = 6

DATA_QUALITY_OK = "正常"
DATA_QUALITY_ISSUE = "异常"
DATA_QUALITY_UNMAPPED = "映射未知"


@dataclass
class BookProbe:
    spread_pct: float | None = None
    slippage_pct: float | None = None
    too_thin: bool = False


@dataclass
class Candidate:
    symbol: str
    asset: str
    name: str
    coingecko_id: str | None
    price: float
    change_24h_pct: float | None
    rvol50: float | None
    market_cap_usd: float | None
    quote_volume_24h_usd: float | None
    btc_change_24h_pct: float | None
    rel_strength_pp: float | None
    conditions: list[ConditionResult] = field(default_factory=list)
    score: int = 0
    tier: str | None = None
    data_quality: str = DATA_QUALITY_OK
    veto: list[VetoHit] = field(default_factory=list)
    distribution_signals: list[str] = field(default_factory=list)
    # 合约杠杆数据（VETO_LEVERAGE 的输入）。没有合约的币留 None，界面显示「—」。
    # 和 distribution_signals 同样的理由存进快照：以后要给阈值做敏感性扫描时，
    # 不必把 K 线和合约数据再取一遍。
    oi_change_24h_pct: float | None = None
    funding_8h_pct: float | None = None
    oi_notional_usd: float | None = None

    @property
    def score_text(self) -> str:
        return f"{self.score}/{len(self.conditions)}" if self.conditions else "0/0"

    @property
    def veto_codes(self) -> list[str]:
        """所有命中的代码，**含观察项**。

        故意不把观察项剔出去：快照和回测都按这个字段统计，剔掉就等于停止
        测量这条规则到底有没有用。要不要当成否决结论，看 blocking / advisory。
        """
        return veto_service.triggered_codes(self.veto)

    @property
    def blocking_veto_codes(self) -> list[str]:
        """真正算「一票否决」的那些。"""
        return veto_service.blocking_codes(self.veto)

    @property
    def advisory_veto_codes(self) -> list[str]:
        """观察项：只是提示，不构成否决。"""
        return veto_service.advisory_codes(self.veto)

    @property
    def unknown_veto_codes(self) -> list[str]:
        return veto_service.unknown_codes(self.veto)

    @property
    def passed_all_veto(self) -> bool:
        """是否没有命中任何**硬**否决项（观察项不算）。"""
        return not self.blocking_veto_codes


@dataclass
class ScanResult:
    scanned_symbols: int
    prescreened_skipped: int
    full_computed: int
    end_utc: str | None
    scan_started_utc: str
    rvol_basis: str
    # 这一轮实际扫了多久（墙钟秒）。2026-10-11 起才记：界面上那行小字要显示「用时」，
    # 而它没法事后补算（end_utc 是**数据截止**时刻，跟扫描开始时间不是一回事，
    # 实时扫描下两者能差出半小时）。老快照读回来是 None，界面显示占位符。
    duration_seconds: float | None = None
    candidates: list[Candidate] = field(default_factory=list)
    btc_change_24h_pct: float | None = None
    # 通过粗筛、但被认出是代币化股票 / ETF 而剔掉的交易对（见 docs 19.4）。
    # 单独记一份，否则「池子为什么变小了」会变成一个说不清的问题。
    excluded_tokenized: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def strong_count(self) -> int:
        return sum(1 for c in self.candidates if c.tier == settings.TIER_STRONG)

    @property
    def watch_count(self) -> int:
        return sum(1 for c in self.candidates if c.tier == settings.TIER_WATCH)

    @property
    def no_data(self) -> bool:
        """这一轮一个候选都没算出来、却积了一堆错误——数据源挂了，不是行情冷清（第 45 节）。

        `full_computed == 0` 单独不够：粗筛把池子整个滤掉时它也是 0，但那种情况
        `errors` 是空的。两个条件合起来才是「请求全失败、什么都没算出来」。
        2026-10-11 14:37 那轮 Binance 全量 HTTP 451 就是这个样子。
        """
        return self.full_computed == 0 and bool(self.errors)

    @property
    def data_issue_count(self) -> int:
        return sum(1 for c in self.candidates if c.data_quality != DATA_QUALITY_OK)


def _utc_iso(ms: int) -> str:
    return (
        datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
    )


def base_asset_of(symbol: str) -> str:
    suffix = settings.QUOTE_ASSET
    return symbol[: -len(suffix)] if symbol.endswith(suffix) else symbol


def sort_candidates(candidates: Sequence[Candidate]) -> list[Candidate]:
    """5/5 优先，同等级按 RVOL50、涨幅排序（与界面口径一致）。"""
    return sorted(
        candidates,
        key=lambda c: (
            -c.score,
            -(c.rvol50 or 0.0),
            -(c.change_24h_pct or 0.0),
        ),
    )


class ScanService:
    def __init__(
        self,
        binance: BinanceClient,
        coingecko: CoinGeckoClient | None = None,
        mapper: SymbolMapper | None = None,
        futures: BinanceFuturesClient | None = None,
        cfg: settings.Settings | None = None,
        now_provider: Callable[[], int] | None = None,
        veto_enrichers: Sequence[VetoEnricher] = (),
    ) -> None:
        self.binance = binance
        self.coingecko = coingecko
        self.mapper = mapper
        self.futures = futures
        self.cfg = cfg or settings.Settings()
        # 时钟可注入：测试里不依赖真实时间。
        self._now_provider = now_provider or (lambda: int(time.time() * 1000))
        self.veto_enrichers = tuple(veto_enrichers)

    # -- 粗筛 -----------------------------------------------------------

    def prescreen(
        self, end_time_ms: int | None = None
    ) -> tuple[list[str], dict[str, float], int]:
        symbols = self.binance.spot_usdt_symbols()
        if end_time_ms is not None:
            return self._prescreen_historical(symbols, end_time_ms)
        tickers = self.binance.tickers()
        kept = [
            symbol
            for symbol in symbols
            if symbol in tickers
            and tickers[symbol].change_pct_24h >= self.cfg.prescreen_min_change_pct
        ]
        prices = {symbol: tickers[symbol].last_price for symbol in kept}
        return kept, prices, len(symbols)

    def _prescreen_historical(
        self, symbols: Sequence[str], end_time_ms: int
    ) -> tuple[list[str], dict[str, float], int]:
        """历史回归的粗筛：逐个币拉历史 K 线算滚动 24h 涨幅。

        不能沿用实时 ticker：ticker 反映的是「今天」的涨跌，用它筛历史时点会把
        今天的强势币选进来、再去算它们过去的表现，等于开了后视镜，回测结论失真。
        代价是每个交易对一次请求（全市场约 490 次），所以这里按
        ``prescreen_workers`` 并发取数；http 层每次请求都新建 opener，没有共享状态。
        """
        needed = settings.ROLLING_WINDOW_HOURS + 2
        workers = max(1, self.cfg.prescreen_workers)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            probes = list(pool.map(lambda s: self._probe_change(s, end_time_ms, needed), symbols))

        kept: list[str] = []
        prices: dict[str, float] = {}
        for symbol, change, close in probes:
            if change is not None and change >= self.cfg.prescreen_min_change_pct:
                kept.append(symbol)
                prices[symbol] = close
        return kept, prices, len(symbols)

    def _probe_change(
        self, symbol: str, end_time_ms: int, needed: int
    ) -> tuple[str, float | None, float | None]:
        """单个币在历史时点的滚动 24h 涨幅与收盘价。拿不到就返回 None。"""
        try:
            rows = self.binance.klines_history(symbol, "1h", end_time_ms, needed)
            closed = market_service.closed_candles(parse_candles(rows), now_ms=end_time_ms)
            change = market_service.rolling_change_pct(market_service.closes_of(closed))
        except Exception:  # 单币缺历史（次新币等）就跳过，不算粗筛失败
            return symbol, None, None
        return symbol, change, closed[-1].close

    # -- 单币精算 -------------------------------------------------------

    def _fetch_candles(self, symbol: str, interval: str, end_time_ms: int | None) -> list[Candle]:
        needed = self.cfg.candles_needed()
        # 多要一根，因为最后一根可能还没走完会被丢掉。
        total = needed + 1
        # Binance 单次最多 1000 根，50 天基线需要 1225 根，所以实时和历史都走翻页。
        cursor = end_time_ms if end_time_ms is not None else self._now_provider()
        rows = self.binance.klines_history(symbol, interval, cursor, total)
        return parse_candles(rows)

    def compute_candidate(
        self,
        symbol: str,
        price: float,
        btc_candles: Sequence[Candle] | None,
        end_time_ms: int | None,
        market: MarketData | None,
        leverage: LeverageSnapshot | None = None,
    ) -> Candidate:
        candles = self._fetch_candles(symbol, "1h", end_time_ms)
        closed = market_service.closed_candles(candles, now_ms=end_time_ms)
        if not closed:
            raise InsufficientHistory("没有已收盘的 K 线")
        # 历史回归时不能拿实时 ticker 当价格，用最后一根完整 K 线的收盘价。
        if end_time_ms is not None or price <= 0:
            price = closed[-1].close
        metrics = market_service.build_metrics(
            candles, btc_candles, rvol_basis=self.cfg.rvol_basis, now_ms=end_time_ms
        )

        data_quality = DATA_QUALITY_OK
        missing: list[str] = []
        if market is None:
            data_quality = DATA_QUALITY_UNMAPPED
            missing.append("CoinGecko 映射")

        values = {
            "change_24h_pct": metrics.change_24h_pct,
            "rvol50": metrics.rvol50,
            "market_cap_usd": market.market_cap_usd if market else None,
            "quote_volume_24h_usd": metrics.quote_volume_24h_usd,
            "rel_strength_pp": metrics.rel_strength_pp,
        }
        conditions = scoring_service.evaluate(values)
        total = scoring_service.score(conditions)

        distribution = market_service.distribution_signals(closed)
        probe = self._probe_book(symbol)

        ctx = VetoContext(
            bid_ask_spread_pct=probe.spread_pct,
            planned_slippage_pct=probe.slippage_pct,
            book_too_thin=probe.too_thin,
            oi_change_24h_pct=leverage.oi_change_24h_pct if leverage else None,
            funding_8h_pct=leverage.funding_8h_pct if leverage else None,
            distribution_signals=distribution,
            distribution_data_available=bool(distribution) or len(candles) >= 48,
            data_quality_ok=data_quality == DATA_QUALITY_OK,
            missing_fields=missing,
        )
        for enricher in self.veto_enrichers:
            try:
                enricher.enrich(
                    symbol,
                    base_asset_of(symbol),
                    market.coingecko_id if market else None,
                    ctx,
                    end_time_ms=end_time_ms,
                )
            except Exception:
                continue

        return Candidate(
            symbol=symbol,
            asset=base_asset_of(symbol),
            name=market.name if market else base_asset_of(symbol),
            coingecko_id=market.coingecko_id if market else None,
            price=price,
            change_24h_pct=metrics.change_24h_pct,
            rvol50=metrics.rvol50,
            market_cap_usd=market.market_cap_usd if market else None,
            quote_volume_24h_usd=metrics.quote_volume_24h_usd,
            btc_change_24h_pct=metrics.btc_change_24h_pct,
            rel_strength_pp=metrics.rel_strength_pp,
            conditions=conditions,
            score=total,
            tier=scoring_service.classify(total),
            data_quality=data_quality,
            veto=veto_service.run_all(ctx),
            distribution_signals=distribution,
            oi_change_24h_pct=leverage.oi_change_24h_pct if leverage else None,
            funding_8h_pct=leverage.funding_8h_pct if leverage else None,
            oi_notional_usd=leverage.oi_notional_usd if leverage else None,
        )

    def _probe_book(self, symbol: str) -> BookProbe:
        try:
            depth = self.binance.depth(symbol, limit=100)
        except Exception:
            return BookProbe()
        bid, ask = top_of_book(depth)
        try:
            spread = market_service.bid_ask_spread_pct(bid, ask)
            slippage = market_service.slippage_pct(
                depth.get("asks", []), depth.get("bids", []), settings.DEPTH_PROBE_NOTIONAL_USD
            )
        except ValueError:
            return BookProbe()
        if not math.isfinite(slippage):
            # 不留 inf 到 JSON / 界面里，用显式标志表达「盘口太薄」。
            return BookProbe(spread_pct=spread, slippage_pct=None, too_thin=True)
        return BookProbe(spread_pct=spread, slippage_pct=slippage)

    # -- 主流程 ---------------------------------------------------------

    def run(
        self,
        symbols: Sequence[str] | None = None,
        end_time_ms: int | None = None,
        market_overrides: Mapping[str, float] | None = None,
    ) -> ScanResult:
        started_ms = self._now_provider()
        started = _utc_iso(started_ms)
        errors: dict[str, str] = {}

        if symbols is not None:
            candidates_symbols = list(symbols)
            try:
                all_tickers = self.binance.tickers()
                prices = {
                    symbol: all_tickers[symbol].last_price
                    for symbol in candidates_symbols
                    if symbol in all_tickers
                }
            except Exception as exc:
                errors["tickers"] = str(exc)
                prices = {}
            scanned = len(candidates_symbols)
            skipped = 0
        else:
            candidates_symbols, prices, scanned = self.prescreen(end_time_ms)
            skipped = scanned - len(candidates_symbols)

        btc_candles: list[Candle] = []
        btc_closed: list[Candle] = []
        btc_change: float | None = None
        try:
            btc_candles = self._fetch_candles("BTCUSDT", "1h", end_time_ms)
            btc_closed = market_service.closed_candles(btc_candles, now_ms=end_time_ms)
            btc_change = market_service.rolling_change_pct(market_service.closes_of(btc_closed))
        except Exception as exc:  # BTC 拿不到就退化成「无相对强度」
            errors["BTCUSDT"] = str(exc)

        # 代币化股票 / ETF 不是加密资产（docs 19.4）。身份只能靠 CoinGecko 映射确认，
        # 所以放在这里剔——**在截断候选数和拉 K 线之前**，否则它们会白占名额。
        report = self._resolve_markets(candidates_symbols, errors)
        excluded_tokenized = [
            symbol for symbol in candidates_symbols if base_asset_of(symbol) in report.tokenized
        ]
        if excluded_tokenized:
            dropped = set(excluded_tokenized)
            candidates_symbols = [s for s in candidates_symbols if s not in dropped]

        candidates_symbols = candidates_symbols[: self.cfg.max_full_compute]
        # 只带这轮真正会算的币去问市值，别为被截断的币多花一次请求。
        wanted_bases = {base_asset_of(s) for s in candidates_symbols}
        mapping = {
            asset: coin_id
            for asset, coin_id in report.resolved.items()
            if asset in wanted_bases
        }

        markets = self._load_markets(mapping, market_overrides, errors)
        leverage = self._load_leverage(candidates_symbols, end_time_ms, errors)

        results: list[Candidate] = []
        for symbol in candidates_symbols:
            asset = base_asset_of(symbol)
            market = markets.get(asset)
            price = prices.get(symbol, 0.0)
            try:
                results.append(
                    self.compute_candidate(
                        symbol, price, btc_candles, end_time_ms, market, leverage.get(symbol)
                    )
                )
            except InsufficientHistory as exc:
                errors[symbol] = f"历史数据不足：{exc}"
            except Exception as exc:
                errors[symbol] = str(exc)

        # 数据截止时刻 = 用到的最后一根完整 K 线的收盘时间。回测（M8）要靠它定位入场时刻，
        # 所以实时扫描也必须记下来，不能只在 --end-time 模式下才有值。
        end_utc = None
        if end_time_ms is not None:
            end_utc = datetime.fromtimestamp(end_time_ms / 1000, tz=timezone.utc).isoformat()
        elif btc_closed:
            end_utc = _utc_iso(btc_closed[-1].open_time_ms + market_service.HOUR_MS)

        return ScanResult(
            scanned_symbols=scanned,
            prescreened_skipped=skipped,
            full_computed=len(results),
            end_utc=end_utc,
            scan_started_utc=started,
            rvol_basis=self.cfg.rvol_basis,
            # 和 started 走同一个时钟（`_now_provider`），测试里注入的固定钟也适用。
            duration_seconds=max(0.0, (self._now_provider() - started_ms) / 1000),
            candidates=sort_candidates(results),
            btc_change_24h_pct=btc_change,
            excluded_tokenized=excluded_tokenized,
            errors=errors,
        )

    def _resolve_markets(
        self, symbols: Sequence[str], errors: dict[str, str]
    ) -> mapping_service.ResolveReport:
        """解析 baseAsset -> coingecko_id，并给出代币化股票名单。"""
        if not self.cfg.use_coingecko or self.coingecko is None:
            return mapping_service.ResolveReport()
        if self.mapper is None:
            try:
                self.mapper = SymbolMapper.from_coins(self.coingecko.coins_list())
            except Exception as exc:
                errors["coingecko:list"] = str(exc)
                return mapping_service.ResolveReport()

        report = mapping_service.resolve_symbol_map(
            self.mapper,
            [base_asset_of(symbol) for symbol in symbols],
            fetch_binance_bases=self._binance_base_lookup,
        )
        if report.ambiguous:
            errors["coingecko:ambiguous"] = (
                "撞名且无法自证身份：" + ", ".join(report.ambiguous)
            )
        return report

    def _binance_base_lookup(self, coin_ids: Sequence[str]) -> Mapping[str, str]:
        """问 CoinGecko 这些 coin id 在 Binance 以什么 baseAsset 交易。失败就放弃自证。"""
        try:
            return self.coingecko.binance_spot_bases(coin_ids)
        except Exception:
            return {}

    def _load_leverage(
        self,
        symbols: Sequence[str],
        end_time_ms: int | None,
        errors: dict[str, str],
    ) -> dict[str, LeverageSnapshot]:
        """并发取候选币的合约杠杆数据（OI 变化 + 资金费率）。

        只对**真的有永续合约**的币发请求——现货里 500 个交易对只有约 7 成有合约，
        先按 exchangeInfo 的清单挡一道，省掉必然 404 的调用。没有合约不是错误，
        对应候选的 VETO_LEVERAGE 会保持 unknown。
        """
        if self.futures is None:
            return {}
        try:
            perps = self.futures.perp_symbols()
        except Exception as exc:
            errors["futures:exchangeInfo"] = str(exc)
            return {}

        wanted = [symbol for symbol in symbols if symbol in perps]
        if not wanted:
            return {}

        snapshots: dict[str, LeverageSnapshot] = {}
        with ThreadPoolExecutor(max_workers=LEVERAGE_WORKERS) as pool:
            pending = {
                pool.submit(self.futures.leverage_snapshot, symbol, end_time_ms): symbol
                for symbol in wanted
            }
            for future, symbol in pending.items():
                try:
                    snapshot = future.result()
                except Exception as exc:  # 单个币取不到不该中断整轮扫描
                    errors[f"futures:{symbol}"] = str(exc)
                    continue
                if snapshot is not None:
                    snapshots[symbol] = snapshot
        return snapshots

    def _load_markets(
        self,
        mapping: Mapping[str, str],
        overrides: Mapping[str, float] | None,
        errors: dict[str, str],
    ) -> dict[str, MarketData]:
        markets: dict[str, MarketData] = {}
        if mapping and self.coingecko is not None:
            try:
                fetched = self.coingecko.markets(list(mapping.values()))
                for asset, coin_id in mapping.items():
                    data = fetched.get(coin_id)
                    if data is not None:
                        markets[asset] = data
            except Exception as exc:
                errors["coingecko:markets"] = str(exc)

        # 历史回归用：直接用已知市值覆盖，避免拿到当下的市值。
        for asset, market_cap in (overrides or {}).items():
            markets[asset] = MarketData(
                coingecko_id=mapping.get(asset, asset.lower()),
                name=asset,
                symbol=asset,
                market_cap_usd=market_cap,
                total_volume_usd=None,
                price_usd=None,
            )
        return markets
