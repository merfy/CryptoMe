"""Binance baseAsset -> CoinGecko id 的解析。

两级，越往后越慢但越权威：

1. CoinGecko 里该符号只有一个候选 —— 直接采用（快，绝大多数币走这条）。
2. 符号撞名 —— 问 CoinGecko「这个 coin 在 Binance 上以哪个 baseAsset 交易」，
   唯一命中才采用。

第 2 步是必须的，不是优化：Binance 现货 491 个 baseAsset 里有 **172 个**
在 CoinGecko 撞名（连 `BTC` / `ADA` / `AVAX` 都撞——链上包装币、桥接币、
同名迷因币都用了同一个 symbol）。只按「撞名就不猜」处理，等于一次性放弃
三分之一的市场：拿不到市值 → 少一个打分条件 → 同时命中 VETO_DATA_QUALITY，
一个映射问题会串成两个业务结论，还会把回测统计带偏。

关键点：自证身份必须用**可核对的外部数据**（CoinGecko 记录的 Binance 交易对），
而不是「按市值挑最大的那个」之类的猜测。视频里作者把 `0G` 念成 `OG`（两个毫不
相干的币，涨跌相反）就是猜错的代价。

第三种结局是**识别出这不是加密资产**：现货池里混着代币化股票 / 杠杆 ETF（bStocks），
它们能通过粗筛、能拿到市值，只是不该被当成「有催化剂的加密资产」推给人看
（见 docs/01-动量扫描器.md 19.4）。这类单独归到 `tokenized`，不进候选池。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from projects.momentum_scanner.clients.coingecko import (
    STATUS_AMBIGUOUS,
    STATUS_UNIQUE,
    Resolution,
    SymbolMapper,
)

Fetcher = Callable[[Sequence[str]], Mapping[str, str]]


@dataclass
class ResolveReport:
    """解析结果 + 各路径的计数，方便回答「为什么这个币是映射未知」。"""

    resolved: dict[str, str] = field(default_factory=dict)
    unique: int = 0
    by_binance: int = 0
    # baseAsset -> coin id。身份确定，但不是加密资产，所以不进 resolved。
    tokenized: dict[str, str] = field(default_factory=dict)
    ambiguous: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def unresolved(self) -> list[str]:
        return sorted(self.ambiguous + self.missing)


def pick_binance_match(
    base_asset: str,
    candidates: Sequence[str],
    bases_by_coin_id: Mapping[str, str],
) -> str | None:
    """撞名的候选里，唯一一个在 Binance 以 ``base_asset`` 挂牌的 coin id。

    找不到、或者（理论上不该发生）不止一个，都返回 None —— 宁可标未知。
    """
    wanted = base_asset.upper()
    hits = [
        coin_id
        for coin_id in candidates
        if bases_by_coin_id.get(coin_id, "").upper() == wanted
    ]
    return hits[0] if len(hits) == 1 else None


def resolve_symbol_map(
    mapper: SymbolMapper,
    base_assets: Sequence[str],
    *,
    fetch_binance_bases: Fetcher,
) -> ResolveReport:
    """解析一批 baseAsset。撞名的那些才会触发那次额外请求。"""
    report = ResolveReport()
    ambiguous: list[str] = []
    candidates_of: dict[str, tuple[str, ...]] = {}

    for asset in dict.fromkeys(base_assets):
        resolution = mapper.resolve(asset)
        if resolution.status == STATUS_UNIQUE and resolution.coingecko_id:
            if _accept(asset, resolution.coingecko_id, report, mapper):
                report.unique += 1
        elif resolution.status == STATUS_AMBIGUOUS:
            ambiguous.append(asset)
            candidates_of[asset] = resolution.candidates
        else:
            report.missing.append(asset)

    if ambiguous:
        # 一次请求把全部撞名候选的「Binance 挂牌情况」问回来。
        wanted_ids = [coin_id for asset in ambiguous for coin_id in candidates_of[asset]]
        bases_by_coin_id = fetch_binance_bases(wanted_ids) or {}
        for asset in ambiguous:
            hit = pick_binance_match(asset, candidates_of[asset], bases_by_coin_id)
            if hit:
                if _accept(asset, hit, report, mapper):
                    report.by_binance += 1
            else:
                report.ambiguous.append(asset)

    return report


def _accept(
    asset: str, coin_id: str, report: ResolveReport, mapper: SymbolMapper
) -> bool:
    """把解析结果归类。返回 False 表示「身份确定，但是代币化股票，不进池」。"""
    if mapper.is_tokenized_asset(coin_id):
        report.tokenized[asset] = coin_id
        return False
    report.resolved[asset] = coin_id
    return True


def describe(report: ResolveReport) -> str:
    text = f"符号映射：唯一 {report.unique} · 靠 Binance 挂牌自证 {report.by_binance}"
    if report.tokenized:
        text += f" · 代币化股票剔除 {len(report.tokenized)}"
    if report.ambiguous:
        text += f" · 撞名未自证 {len(report.ambiguous)}（{', '.join(report.ambiguous[:8])}）"
    if report.missing:
        text += (
            f" · CoinGecko 无此符号 {len(report.missing)}"
            f"（{', '.join(report.missing[:8])}）"
        )
    return text
