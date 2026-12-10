"""Market overview aggregation service for CryptoMe default homepage.

Combines free public crypto market, derivatives, macro/sentiment, and RSS news
feeds with local historical klines and CryptoMe workbench signals.
"""

from __future__ import annotations

import email.utils
import gzip
import html
import json
import os
import re
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from crypto_core.http import get_json
from crypto_core.market_data import (
    LEVERAGED_TOKEN_SUFFIXES,
    STABLE_BASE_ASSETS,
    load_symbol_candles,
)
from crypto_core.models import DAY_MS, Candle
from crypto_core.paths import MARKET_DATA_DIR, SCANNER_DATA_DIR

JsonFetcher = Callable[[str, Mapping[str, Any], float, str | None], Any]
TextFetcher = Callable[[str, float, str | None], str]

CORE_SYMBOLS: tuple[str, ...] = (
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
)
DERIVATIVE_SYMBOLS: tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
MINI_CHART_SYMBOLS: tuple[str, ...] = ("BTCUSDT", "ETHUSDT")

ASSET_NAMES: dict[str, str] = {
    "BTC": "Bitcoin",
    "ETH": "Ethereum",
    "SOL": "Solana",
    "BNB": "BNB",
    "XRP": "XRP",
}

RSS_FEEDS: tuple[tuple[str, str, str], ...] = (
    ("PANews", "zh", "https://www.panewslab.com/rss.xml"),
    ("深潮 TechFlow", "zh", "https://www.techflowpost.com/rss.aspx"),
    ("动区 BlockTempo", "zh", "https://www.blocktempo.com/feed/"),
    ("ABMedia", "zh", "https://abmedia.io/feed"),
    ("CoinDesk", "en", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("The Block", "en", "https://www.theblock.co/rss.xml"),
    ("Cointelegraph", "en", "https://cointelegraph.com/rss"),
    ("Decrypt", "en", "https://decrypt.co/feed"),
)

MARKET_TTL_SECONDS = 60.0
MACRO_TTL_SECONDS = 600.0
NEWS_TTL_SECONDS = 300.0
FUNDING_INFO_TTL_SECONDS = 3600.0

BINANCE_SPOT_URL = "https://api.binance.com"
BINANCE_FAPI_URL = "https://fapi.binance.com"
COINBASE_URL = "https://api.exchange.coinbase.com"
COINGECKO_GLOBAL_URL = "https://api.coingecko.com/api/v3/global"
ALTERNATIVE_FNG_URL = "https://api.alternative.me/fng/"
DEFILLAMA_STABLECOINS_URL = "https://stablecoins.llama.fi/stablecoins"

_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_NON_WORD_RE = re.compile(r"[^\w\u4e00-\u9fff]+")

_CATEGORY_KEYWORDS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "security",
        "安全/黑天鹅",
        (
            "hack", "hacked", "exploit", "exploited", "stolen", "breach",
            "depeg", "insolvency", "bankrupt", "bankruptcy", "rug pull",
            "黑客", "被盗", "漏洞", "攻击", "脱锚", "破产", "清算危机", "暴雷",
        ),
    ),
    (
        "macro",
        "宏观/联储",
        (
            "fed", "fomc", "cpi", "pce", "ppi", "nonfarm", "payroll", "powell",
            "rate cut", "rate hike", "interest rate", "treasury", "tariff", "inflation",
            "recession", "macro", "gdp", "boe", "ecb", "boj",
            "美联储", "联储", "降息", "加息", "利率", "非农", "通胀", "鲍威尔", "关税", "美债", "央行", "宏观",
        ),
    ),
    (
        "etf",
        "ETF/机构",
        (
            "etf", "blackrock", "fidelity", "grayscale", "ibit", "etha", "fbtc",
            "microstrategy", "strategy", "institutional", "inflow", "outflow", "treasury reserve",
            "贝莱德", "富达", "灰度", "微策略", "机构", "净流入", "净流出", "现货etf", "储备",
        ),
    ),
    (
        "regulation",
        "监管/政策",
        (
            "sec", "cftc", "doj", "lawsuit", "regulation", "regulatory", "bill",
            "senate", "congress", "mica", "license", "ban", "fine", "settlement",
            "监管", "法案", "起诉", "合规", "牌照", "制裁", "禁令", "政策", "证监会",
        ),
    ),
    (
        "exchange",
        "交易所/上币",
        (
            "binance", "coinbase", "okx", "bybit", "upbit", "kraken", "bitget",
            "listing", "delist", "launchpool", "perpetual", "futures",
            "币安", "欧易", "上线", "下架", "上币", "永续合约", "交易所",
        ),
    ),
)

_HIGH_IMPORTANCE_KEYWORDS: tuple[str, ...] = (
    "etf", "fed", "fomc", "cpi", "powell", "sec", "blackrock", "microstrategy",
    "rate cut", "rate hike", "tariff", "hack", "exploit", "depeg", "bankrupt",
    "binance", "coinbase", "bitcoin", "ethereum", "btc", "eth", "sol",
    "美联储", "降息", "加息", "非农", "鲍威尔", "贝莱德", "微策略", "黑客", "被盗",
    "脱锚", "暴雷", "净流入", "净流出", "监管", "法案", "比特币", "以太坊", "突破", "新高",
    "暴跌", "飙升", "清算", "关税", "上线",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_proxy(explicit: str | None) -> str | None:
    if explicit is not None:
        return explicit
    return (
        os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
        or None
    )


def _default_text_fetcher(url: str, timeout: float, proxy: str | None) -> str:
    handlers: list[urllib.request.BaseHandler] = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
            "Accept-Encoding": "gzip",
        },
    )
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read()
        if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return raw.decode("utf-8", errors="replace")


def _to_float(val: Any) -> float | None:
    if val in (None, ""):
        return None
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if tag else ""


def _clean_text(raw: str | None, max_len: int = 140) -> str:
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    stripped = _TAG_RE.sub(" ", unescaped)
    compact = _WHITESPACE_RE.sub(" ", stripped).strip()
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip() + "…"


def _parse_pub_timestamp(raw: str | None) -> int | None:
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except (TypeError, ValueError, IndexError):
        pass
    try:
        normalized = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except ValueError:
        return None


def classify_news_item(title: str, summary: str = "") -> tuple[str, str, bool]:
    """Return (category_key, category_label_zh, important)."""
    haystack = f"{title} {summary}".lower()
    category = "market"
    category_label = "市场动态"
    for key, label, keywords in _CATEGORY_KEYWORDS:
        if any(kw in haystack for kw in keywords):
            category = key
            category_label = label
            break

    important = category in {"security", "macro", "etf", "regulation"} or any(
        kw in haystack for kw in _HIGH_IMPORTANCE_KEYWORDS
    )
    return category, category_label, important


def _normalize_headline_key(title: str) -> str:
    cleaned = _NON_WORD_RE.sub("", title.lower())
    return cleaned[:48]


def parse_feed_xml(
    xml_text: str,
    *,
    source: str,
    lang: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Parse RSS 2.0 or Atom XML into normalized news item dicts."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        return []

    root_name = _local_tag(root.tag)
    entries: list[ET.Element] = []
    if root_name == "rss":
        channel = next((child for child in root if _local_tag(child.tag) == "channel"), None)
        if channel is not None:
            entries = [child for child in channel if _local_tag(child.tag) == "item"]
    elif root_name == "feed":
        entries = [child for child in root if _local_tag(child.tag) == "entry"]
    else:
        entries = [el for el in root.iter() if _local_tag(el.tag) in {"item", "entry"}]

    items: list[dict[str, Any]] = []
    for entry in entries[: max(1, limit * 2)]:
        try:
            title = ""
            link = ""
            summary_raw = ""
            pub_raw = ""
            for child in entry:
                tag = _local_tag(child.tag)
                text = (child.text or "").strip()
                if tag == "title" and not title:
                    title = _clean_text(text, max_len=200)
                elif tag == "link":
                    href = (child.attrib.get("href") or "").strip()
                    rel = (child.attrib.get("rel") or "alternate").strip()
                    if href and (not link or rel == "alternate"):
                        link = href
                    elif text and not link:
                        link = text
                elif tag in {"description", "summary", "encoded", "content"} and not summary_raw:
                    summary_raw = text
                elif tag in {"pubdate", "published", "updated", "date"} and not pub_raw:
                    pub_raw = text

            if not title or not link:
                continue

            ts = _parse_pub_timestamp(pub_raw) or int(time.time())
            iso_time = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")
            summary = _clean_text(summary_raw, max_len=140)
            if summary == title:
                summary = ""
            category, category_label, important = classify_news_item(title, summary)
            items.append(
                {
                    "id": f"{source}:{ts}:{_normalize_headline_key(title)[:16]}",
                    "title": title,
                    "summary": summary,
                    "url": link,
                    "source": source,
                    "lang": lang,
                    "published_ts": ts,
                    "published_at": iso_time,
                    "category": category,
                    "category_label": category_label,
                    "important": important,
                }
            )
            if len(items) >= limit:
                break
        except Exception:
            continue
    return items


def classify_oi_quadrant(
    change_24h_pct: float | None,
    oi_change_24h_pct: float | None,
) -> dict[str, str]:
    """Classify price vs OI 24h change into 4 classic positioning quadrants."""
    if change_24h_pct is None or oi_change_24h_pct is None:
        return {
            "code": "unknown",
            "label": "数据不足",
            "tone": "neutral",
            "meaning": "缺少 24h 价格或持仓量变化数据",
        }
    price_up = change_24h_pct >= 0
    oi_up = oi_change_24h_pct >= 0
    if price_up and oi_up:
        return {
            "code": "long_build",
            "label": "价涨量增·多头建仓",
            "tone": "pos",
            "meaning": "价格上行伴随杠杆未平仓增加，增量资金主动做多",
        }
    if price_up and not oi_up:
        return {
            "code": "short_cover",
            "label": "价涨量减·空头回补",
            "tone": "warn",
            "meaning": "价格反弹但持仓下降，主要是空头止损/平仓推动，持续性需现货接力",
        }
    if not price_up and oi_up:
        return {
            "code": "short_build",
            "label": "价跌量增·空头加码",
            "tone": "neg",
            "meaning": "价格下跌同时持仓放大，空头主动开仓施压，下破动能较强",
        }
    return {
        "code": "long_unwind",
        "label": "价跌量减·多头出清",
        "tone": "neutral",
        "meaning": "下跌伴随杠杆去化，多头止损或爆仓出清，抛压逐步释放",
    }


def compute_coinbase_premium(
    coinbase_price: float | None,
    binance_price: float | None,
) -> dict[str, Any]:
    """Compute Coinbase USD vs Binance USDT premium in pct and bps."""
    if not coinbase_price or not binance_price or binance_price <= 0:
        return {
            "coinbase_price": coinbase_price,
            "binance_price": binance_price,
            "premium_pct": None,
            "premium_bps": None,
            "label": "暂不可用",
            "tone": "neutral",
        }
    pct = (coinbase_price / binance_price - 1.0) * 100.0
    bps = pct * 100.0
    if bps >= 5.0:
        label, tone = "美盘现货买盘主导", "pos"
    elif bps <= -5.0:
        label, tone = "美盘现货抛压", "neg"
    else:
        label, tone = "基本平水", "neutral"
    return {
        "coinbase_price": round(coinbase_price, 2),
        "binance_price": round(binance_price, 2),
        "premium_pct": round(pct, 4),
        "premium_bps": round(bps, 2),
        "label": label,
        "tone": tone,
    }


def _fng_label_zh(value: int | None, classification: str | None) -> str:
    if value is not None:
        if value <= 20:
            return "极度恐惧"
        if value <= 40:
            return "恐惧"
        if value < 60:
            return "中性"
        if value < 80:
            return "贪婪"
        return "极度贪婪"
    mapping = {
        "Extreme Fear": "极度恐惧",
        "Fear": "恐惧",
        "Neutral": "中性",
        "Greed": "贪婪",
        "Extreme Greed": "极度贪婪",
    }
    return mapping.get(classification or "", "未知")


def _compute_sma(candles: Sequence[Candle], window: int) -> float | None:
    if len(candles) < window:
        return None
    tail = candles[-window:]
    return sum(c.close for c in tail) / float(window)


def _trend_state(
    price: float | None,
    sma50: float | None,
    sma200: float | None,
) -> tuple[str, str, str]:
    if price is None or price <= 0 or sma50 is None or sma200 is None:
        return ("unknown", "趋势未知", "neutral")
    if price >= sma50 and price >= sma200 and sma50 >= sma200:
        return ("bull", "多头排列", "pos")
    if price >= sma50 and price < sma200:
        return ("recovering", "反弹修复", "warn")
    if price < sma50 and price >= sma200:
        return ("pullback", "多头回踩", "warn")
    return ("bear", "空头压制", "neg")


def _smart_money_divergence(
    top_pos_ratio: float | None,
    global_acc_ratio: float | None,
) -> dict[str, str]:
    if top_pos_ratio is None or global_acc_ratio is None:
        return {"label": "数据不足", "tone": "neutral", "summary": "缺少多空持仓对比数据"}
    diff = top_pos_ratio - global_acc_ratio
    if top_pos_ratio >= 1.15 and diff >= 0.15:
        return {
            "label": "大户更偏多",
            "tone": "pos",
            "summary": "大户持仓多空比显著高于全网账户多空比，聪明钱偏向多头",
        }
    if top_pos_ratio <= 0.95 and diff <= -0.15:
        return {
            "label": "大户防守/偏空",
            "tone": "neg",
            "summary": "散户账户偏多但大户持仓明显更保守，警惕多头拥挤回调",
        }
    if global_acc_ratio >= 2.0 and top_pos_ratio < global_acc_ratio:
        return {
            "label": "散户追多偏挤",
            "tone": "warn",
            "summary": "全网多头账户占比过高且大户未同步加码，注意插针清洗",
        }
    return {
        "label": "多空结构均衡",
        "tone": "neutral",
        "summary": "大户与全网账户多空倾向接近，暂无明显背离",
    }


def compute_local_altcoin_season(market_data_dir: Path) -> dict[str, Any]:
    """Compute 30d & 90d altcoin season index (% outperforming BTC) from local 1d klines."""
    klines_dir = Path(market_data_dir) / "klines" / "1d"
    btc_candles, _ = load_symbol_candles(
        "BTCUSDT", interval="1d", limit=120, allow_network=False, market_data_dir=market_data_dir
    )
    if len(btc_candles) < 31 or not klines_dir.is_dir():
        return {
            "index_30d": None,
            "index_90d": None,
            "sample_size_30d": 0,
            "sample_size_90d": 0,
            "label_zh": "本地日线不足",
            "basis": "Binance 缓存日线样本相对 BTC 跑赢占比",
        }

    btc_last_ms = btc_candles[-1].open_time_ms
    btc_ret_30 = btc_candles[-1].close / btc_candles[-31].close - 1.0 if btc_candles[-31].close > 0 else None
    btc_ret_90 = (
        btc_candles[-1].close / btc_candles[-91].close - 1.0
        if len(btc_candles) >= 91 and btc_candles[-91].close > 0
        else None
    )

    wins_30 = 0
    total_30 = 0
    wins_90 = 0
    total_90 = 0

    for csv_path in sorted(klines_dir.glob("*.csv")):
        sym = csv_path.stem.upper()
        if sym == "BTCUSDT" or not sym.endswith("USDT"):
            continue
        base = sym[:-4]
        if base in STABLE_BASE_ASSETS or base.endswith(LEVERAGED_TOKEN_SUFFIXES):
            continue
        candles, _ = load_symbol_candles(
            sym, interval="1d", limit=100, allow_network=False, market_data_dir=market_data_dir
        )
        if len(candles) < 31:
            continue
        if abs(candles[-1].open_time_ms - btc_last_ms) > 7 * DAY_MS:
            continue
        if btc_ret_30 is not None and candles[-31].close > 0:
            ret_30 = candles[-1].close / candles[-31].close - 1.0
            total_30 += 1
            if ret_30 > btc_ret_30:
                wins_30 += 1
        if btc_ret_90 is not None and len(candles) >= 91 and candles[-91].close > 0:
            ret_90 = candles[-1].close / candles[-91].close - 1.0
            total_90 += 1
            if ret_90 > btc_ret_90:
                wins_90 += 1

    idx_30 = round(wins_30 / total_30 * 100.0, 1) if total_30 > 0 else None
    idx_90 = round(wins_90 / total_90 * 100.0, 1) if total_90 > 0 else None
    ref = idx_90 if idx_90 is not None else idx_30
    if ref is None:
        label_zh = "暂无样本"
    elif ref >= 75:
        label_zh = "山寨季"
    elif ref <= 25:
        label_zh = "比特币季"
    else:
        label_zh = "均衡轮动"

    return {
        "index_30d": idx_30,
        "index_90d": idx_90,
        "sample_size_30d": total_30,
        "sample_size_90d": total_90,
        "label_zh": label_zh,
        "basis": f"基于本地 {max(total_30, total_90)} 个现货日线相对 BTC 表现",
    }


def compute_market_regime(
    *,
    btc_coin: Mapping[str, Any] | None,
    breadth: Mapping[str, Any] | None,
    macro: Mapping[str, Any] | None,
    btc_deriv: Mapping[str, Any] | None,
    coinbase_btc: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Synthesize transparent 5-factor market direction compass."""
    factors: list[dict[str, Any]] = []

    # 1. BTC Trend Structure
    trend_state = (btc_coin or {}).get("trend_state", "unknown")
    vs_sma50 = (btc_coin or {}).get("vs_sma50_pct")
    vs_sma200 = (btc_coin or {}).get("vs_sma200_pct")
    if trend_state == "bull":
        f1 = (2, "pos", "站稳 SMA50 & SMA200 上方", f"偏离50日 {vs_sma50:+.1f}% · 200日 {vs_sma200:+.1f}%")
    elif trend_state == "recovering":
        f1 = (1, "warn", "站上 SMA50 · 仍处 SMA200 下方", f"50日上方 {vs_sma50:+.1f}%，关注200日阻力")
    elif trend_state == "pullback":
        f1 = (0, "warn", "回踩跌破 SMA50 · 守住 SMA200", f"中期多头回调，关注200日 {vs_sma200:+.1f}% 支撑")
    elif trend_state == "bear":
        f1 = (-2, "neg", "位于 SMA50 & SMA200 下方", f"偏离50日 {vs_sma50:+.1f}% · 200日 {vs_sma200:+.1f}%")
    else:
        f1 = (0, "neutral", "日线趋势样本不足", "建议补充本地 1d K 线缓存")
    factors.append({"key": "btc_trend", "label": "BTC 趋势结构", "score": f1[0], "tone": f1[1], "reading": f1[2], "detail": f1[3]})

    # 2. Market Breadth
    adv_ratio = (breadth or {}).get("adv_ratio_pct")
    strong_cnt = (breadth or {}).get("strong_gainers_5pct")
    if adv_ratio is None:
        f2 = (0, "neutral", "广度未就绪", "等待 Binance 现货全市场行情")
    elif adv_ratio >= 65:
        f2 = (2, "pos", f"普涨 ({adv_ratio:.0f}% 上涨)", f"涨幅>5% 家数 {strong_cnt or 0} 个，风险偏好扩散")
    elif adv_ratio >= 48:
        f2 = (1, "neutral", f"偏强分化 ({adv_ratio:.0f}% 上涨)", f"涨幅>5% 家数 {strong_cnt or 0} 个")
    elif adv_ratio >= 30:
        f2 = (-1, "warn", f"偏弱分化 ({adv_ratio:.0f}% 上涨)", "个股结构性行情，注意控制追高")
    else:
        f2 = (-2, "neg", f"普跌防守 ({adv_ratio:.0f}% 上涨)", "多数币种承压，宜轻仓或等待企稳")
    factors.append({"key": "breadth", "label": "市场广度", "score": f2[0], "tone": f2[1], "reading": f2[2], "detail": f2[3]})

    # 3. Liquidity & US Spot Flow
    stables = (macro or {}).get("stablecoins") or {}
    s7 = stables.get("change_7d_pct")
    cb_bps = (coinbase_btc or {}).get("premium_bps")
    liq_score = 0
    liq_parts: list[str] = []
    if s7 is not None:
        if s7 >= 0.4:
            liq_score += 1
            liq_parts.append(f"稳定币7d {s7:+.2f}%")
        elif s7 <= -0.4:
            liq_score -= 1
            liq_parts.append(f"稳定币7d {s7:+.2f}%")
        else:
            liq_parts.append(f"稳定币7d {s7:+.2f}%")
    if cb_bps is not None:
        if cb_bps >= 5.0:
            liq_score += 1
            liq_parts.append(f"CB溢价 {cb_bps:+.1f}bps")
        elif cb_bps <= -5.0:
            liq_score -= 1
            liq_parts.append(f"CB溢价 {cb_bps:+.1f}bps")
        else:
            liq_parts.append(f"CB平水 {cb_bps:+.1f}bps")
    liq_tone = "pos" if liq_score > 0 else ("neg" if liq_score < 0 else "neutral")
    liq_reading = "增量买盘偏强" if liq_score >= 2 else ("活水温和流入" if liq_score == 1 else ("资金边际流出" if liq_score <= -1 else "资金流向中性"))
    factors.append({
        "key": "liquidity",
        "label": "活水与美盘",
        "score": liq_score,
        "tone": liq_tone,
        "reading": liq_reading if liq_parts else "数据未就绪",
        "detail": " · ".join(liq_parts) if liq_parts else "稳定币市值与 Coinbase 溢价暂缺",
    })

    # 4. Leverage Health
    funding_8h = (btc_coin or {}).get("funding_8h_pct")
    oi_chg = (btc_coin or {}).get("oi_change_24h_pct")
    taker = (btc_deriv or {}).get("taker_buy_sell_ratio")
    if funding_8h is None:
        f4 = (0, "neutral", "衍生品未就绪", "等待 Binance 永续接口")
    elif funding_8h >= 0.05:
        f4 = (-1, "warn", f"多头费率偏高 ({funding_8h:+.4f}%)", "杠杆做多成本上升，防多杀多回踩")
    elif funding_8h <= -0.01:
        f4 = (1, "warn", f"负费率 ({funding_8h:+.4f}%)", "空头付费，存在空头回补/逼空弹性")
    else:
        oi_text = f"OI 24h {oi_chg:+.1f}%" if oi_chg is not None else "OI正常"
        taker_text = f"主动买卖比 {taker:.2f}" if taker is not None else ""
        detail = " · ".join(p for p in (oi_text, taker_text) if p)
        f4 = (1, "pos", f"费率健康 ({funding_8h:+.4f}%)", detail)
    factors.append({"key": "leverage", "label": "杠杆健康度", "score": f4[0], "tone": f4[1], "reading": f4[2], "detail": f4[3]})

    # 5. Sentiment Extreme (Contrarian Anchor)
    fng_val = ((macro or {}).get("fear_greed") or {}).get("value")
    if fng_val is None:
        f5 = (0, "neutral", "情绪指数未就绪", "Alternative.me 数据暂缺")
    elif fng_val <= 20:
        f5 = (1, "warn", f"极度恐惧 ({fng_val})", "情绪接近冰点，警惕急跌后的左侧反弹窗口")
    elif fng_val >= 80:
        f5 = (-1, "warn", f"极度贪婪 ({fng_val})", "市场情绪过热，追多赔率下降，宜提高止盈保护")
    elif fng_val >= 55:
        f5 = (1, "pos", f"情绪偏贪婪 ({fng_val})", "风险偏好活跃，顺势环境仍可维持")
    elif fng_val <= 35:
        f5 = (-1, "neutral", f"情绪恐惧 ({fng_val})", "观望情绪较浓，需等放量确认")
    else:
        f5 = (0, "neutral", f"情绪中性 ({fng_val})", "无极端情绪扭曲")
    factors.append({"key": "sentiment", "label": "情绪极值", "score": f5[0], "tone": f5[1], "reading": f5[2], "detail": f5[3]})

    total = sum(int(f["score"]) for f in factors)
    if total >= 5:
        code, label, tone = "bull_trend", "顺势偏多", "pos"
        summary = "趋势结构、市场广度与资金面共振向好，适合优先寻找放量突破与强势回调标的。"
    elif total >= 2:
        code, label, tone = "constructive", "偏多震荡", "pos"
        summary = "整体环境温和偏多但部分因子分化，建议精选主流或高相对强度标的，控制单笔杠杆。"
    elif total <= -4:
        code, label, tone = "defensive", "空头防守", "neg"
        summary = "趋势与广度偏弱、避险情绪占优，不建议盲目追高；重点关注风控仓位或低风险套利。"
    elif fng_val is not None and fng_val <= 20:
        code, label, tone = "panic_watch", "恐慌寻底", "warn"
        summary = "价格结构承压但情绪已进入极度恐惧区间，不宜在恐慌尖峰追空，等待右侧企稳或做资金费率对冲。"
    else:
        code, label, tone = "range_chop", "震荡分化", "warn"
        summary = "多空因子相互抵消，大盘缺乏单边合力；适合区间低吸高抛、观察突破确认或吃息套利。"

    action_hints: list[dict[str, str]] = []
    if code in {"bull_trend", "constructive"}:
        action_hints.append({"text": "适合用强势币动量扫描筛选放量领涨币", "route": "/scanner", "route_label": "前往强势币扫描"})
    else:
        action_hints.append({"text": "趋势不明朗时优先用强势币动量扫描的否决项过滤假突破", "route": "/scanner", "route_label": "查看扫描过滤"})
    action_hints.append({"text": "关注永续资金费率与基差变化，评估 1x 中性套利收益", "route": "/funding-carry", "route_label": "查看费率套利"})

    return {
        "score": total,
        "max_score": 10,
        "code": code,
        "label": label,
        "tone": tone,
        "summary": summary,
        "action_hints": action_hints,
        "factors": factors,
    }


def _build_local_workbench_signals(
    scanner_data_dir: Path,
) -> dict[str, Any]:
    scanner_info: dict[str, Any] = {
        "available": False,
        "as_of_utc": None,
        "strong_count": 0,
        "watch_count": 0,
        "top_candidates": [],
    }
    latest_path = Path(scanner_data_dir) / "latest_scan.json"
    if latest_path.is_file():
        try:
            raw = json.loads(latest_path.read_text(encoding="utf-8"))
            counts = raw.get("counts") or {}
            candidates = raw.get("candidates") or []
            scanner_info = {
                "available": True,
                "as_of_utc": raw.get("end_utc") or raw.get("scan_started_utc"),
                "strong_count": int(counts.get("strong") or 0),
                "watch_count": int(counts.get("watch") or 0),
                "top_candidates": [
                    {
                        "symbol": c.get("symbol"),
                        "tier": c.get("tier"),
                        "score": c.get("score"),
                        "change_24h_pct": c.get("change_24h_pct"),
                        "price": c.get("price"),
                    }
                    for c in candidates[:3]
                    if c.get("symbol")
                ],
            }
        except Exception:
            pass

    carry_info: dict[str, Any] = {"available": False, "top_opportunities": []}
    try:
        from projects.funding_carry.service import compute_opportunities

        opp = compute_opportunities(allow_live_premium=False)
        rows = opp.get("opportunities") or []
        sorted_rows = sorted(
            rows,
            key=lambda r: float(r.get("ann_7d_pct") or r.get("latest_ann_pct") or -999.0),
            reverse=True,
        )
        carry_info = {
            "available": bool(sorted_rows),
            "symbols_count": int(opp.get("symbols_count") or len(sorted_rows)),
            "top_opportunities": [
                {
                    "symbol": r.get("symbol"),
                    "ann_7d_pct": r.get("ann_7d_pct"),
                    "latest_ann_pct": r.get("latest_ann_pct"),
                    "signal": r.get("signal"),
                    "crowding": r.get("crowding"),
                }
                for r in sorted_rows[:2]
            ],
        }
    except Exception:
        pass

    return {
        "scanner": scanner_info,
        "funding_carry": carry_info,
        "paper": None,
    }


class MarketOverviewService:
    """Thread-safe aggregator with layered TTL caches and local JSON snapshot fallback."""

    def __init__(
        self,
        *,
        market_data_dir: Path | None = None,
        scanner_data_dir: Path | None = None,
        proxy: str | None = None,
        json_fetcher: JsonFetcher | None = None,
        text_fetcher: TextFetcher | None = None,
        timeout: float = 8.0,
    ) -> None:
        self.market_data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
        self.scanner_data_dir = Path(scanner_data_dir) if scanner_data_dir else SCANNER_DATA_DIR
        self.proxy = _default_proxy(proxy)
        self._json_fetcher = json_fetcher
        self._text_fetcher = text_fetcher
        self.timeout = timeout

        self._lock = threading.Lock()
        self._market_cache: tuple[float, dict[str, Any]] | None = None
        self._macro_cache: tuple[float, dict[str, Any]] | None = None
        self._news_cache: tuple[float, dict[str, Any]] | None = None
        self._funding_info_cache: tuple[float, dict[str, float]] | None = None
        self._workbench_cache: tuple[float, dict[str, Any]] | None = None
        self._last_full_payload: tuple[float, dict[str, Any]] | None = None
        self._bg_refreshing = False

    @property
    def snapshot_path(self) -> Path:
        return self.market_data_dir / "overview_snapshot.json"

    def _get_json(self, url: str, params: Mapping[str, Any] | None = None) -> Any:
        if self._json_fetcher is not None:
            return self._json_fetcher(url, params or {}, self.timeout, self.proxy)
        return get_json(
            url,
            params,
            timeout=self.timeout,
            proxy=self.proxy,
            max_retries=2,
            backoff_seconds=0.5,
        )

    def _get_text(self, url: str) -> str:
        if self._text_fetcher is not None:
            return self._text_fetcher(url, self.timeout, self.proxy)
        return _default_text_fetcher(url, self.timeout, self.proxy)

    def _load_snapshot(self) -> dict[str, Any] | None:
        if not self.snapshot_path.is_file():
            return None
        try:
            payload = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and "core_coins" in payload:
                return payload
        except Exception:
            return None
        return None

    def _save_snapshot(self, payload: Mapping[str, Any]) -> None:
        try:
            self.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.snapshot_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.snapshot_path)
        except Exception:
            pass

    def _funding_intervals(self) -> dict[str, float]:
        now = time.monotonic()
        with self._lock:
            if (
                self._funding_info_cache is not None
                and (now - self._funding_info_cache[0]) < FUNDING_INFO_TTL_SECONDS
            ):
                return self._funding_info_cache[1]
        rows = self._get_json(f"{BINANCE_FAPI_URL}/fapi/v1/fundingInfo")
        mapping = {
            str(r["symbol"]): float(r.get("fundingIntervalHours") or 8.0)
            for r in (rows or [])
            if isinstance(r, Mapping) and r.get("symbol")
        }
        with self._lock:
            self._funding_info_cache = (now, mapping)
        return mapping

    def _local_daily_context(self, symbol: str, live_price: float | None = None) -> dict[str, Any]:
        candles, _ = load_symbol_candles(
            symbol,
            interval="1d",
            limit=210,
            allow_network=False,
            market_data_dir=self.market_data_dir,
        )
        price = live_price if (live_price is not None and live_price > 0) else (candles[-1].close if candles else None)
        sma50 = _compute_sma(candles, 50)
        sma200 = _compute_sma(candles, 200)
        change_7d_pct: float | None = None
        if len(candles) >= 8 and candles[-8].close > 0 and price is not None:
            change_7d_pct = round((price / candles[-8].close - 1.0) * 100.0, 2)
        vs_sma50 = round((price / sma50 - 1.0) * 100.0, 2) if price and sma50 and sma50 > 0 else None
        vs_sma200 = round((price / sma200 - 1.0) * 100.0, 2) if price and sma200 and sma200 > 0 else None
        t_code, t_label, t_tone = _trend_state(price, sma50, sma200)
        return {
            "price": price,
            "change_7d_pct": change_7d_pct,
            "sma50": round(sma50, 4) if sma50 is not None else None,
            "sma200": round(sma200, 4) if sma200 is not None else None,
            "vs_sma50_pct": vs_sma50,
            "vs_sma200_pct": vs_sma200,
            "trend_state": t_code,
            "trend_label": t_label,
            "trend_tone": t_tone,
            "fallback_points": [
                {"time": c.open_time_ms // 1000, "close": c.close, "volume": c.quote_volume}
                for c in candles[-30:]
            ],
        }

    def _fetch_market_section(self, *, refresh: bool) -> dict[str, Any]:
        now = time.monotonic()
        if not refresh:
            with self._lock:
                if self._market_cache is not None and (now - self._market_cache[0]) < MARKET_TTL_SECONDS:
                    return self._market_cache[1]

        degraded: list[str] = []

        def load_tickers() -> dict[str, dict[str, Any]]:
            rows = self._get_json(f"{BINANCE_SPOT_URL}/api/v3/ticker/24hr")
            out: dict[str, dict[str, Any]] = {}
            for row in rows or []:
                sym = row.get("symbol")
                if sym:
                    out[sym] = row
            return out

        def load_premiums() -> dict[str, dict[str, Any]]:
            intervals = self._funding_intervals()
            rows = self._get_json(f"{BINANCE_FAPI_URL}/fapi/v1/premiumIndex")
            out: dict[str, dict[str, Any]] = {}
            for row in rows or []:
                sym = row.get("symbol")
                if not sym or sym not in CORE_SYMBOLS:
                    continue
                mark = _to_float(row.get("markPrice"))
                idx = _to_float(row.get("indexPrice"))
                rate = _to_float(row.get("lastFundingRate"))
                interval = intervals.get(sym, 8.0) or 8.0
                funding_8h = rate * (8.0 / interval) * 100.0 if rate is not None else None
                basis_bps = ((mark / idx - 1.0) * 10_000.0) if (mark and idx and idx > 0) else None
                out[sym] = {
                    "mark_price": mark,
                    "index_price": idx,
                    "funding_8h_pct": round(funding_8h, 4) if funding_8h is not None else None,
                    "funding_interval_hours": interval,
                    "basis_bps": round(basis_bps, 2) if basis_bps is not None else None,
                    "next_funding_time_ms": int(row.get("nextFundingTime") or 0),
                }
            return out

        def load_oi(sym: str) -> dict[str, Any] | None:
            rows = self._get_json(
                f"{BINANCE_FAPI_URL}/futures/data/openInterestHist",
                {"symbol": sym, "period": "1h", "limit": 25},
            )
            pts = [r for r in (rows or []) if _to_float(r.get("sumOpenInterestValue")) is not None]
            if not pts:
                return None
            latest = pts[-1]
            oi_now = float(latest["sumOpenInterestValue"])
            oi_chg = None
            if len(pts) >= 2:
                latest_ms = int(latest["timestamp"])
                target_ms = latest_ms - 24 * 3_600_000
                base = min(pts, key=lambda r: abs(int(r["timestamp"]) - target_ms))
                oi_then = float(base["sumOpenInterestValue"])
                if oi_then > 0 and (latest_ms - int(base["timestamp"])) >= 18 * 3_600_000:
                    oi_chg = round((oi_now / oi_then - 1.0) * 100.0, 2)
            return {"oi_usd": oi_now, "oi_change_24h_pct": oi_chg}

        def load_kline_4h(sym: str) -> list[dict[str, Any]]:
            rows = self._get_json(
                f"{BINANCE_SPOT_URL}/api/v3/klines",
                {"symbol": sym, "interval": "4h", "limit": 48},
            )
            return [
                {
                    "time": int(r[0]) // 1000,
                    "close": float(r[4]),
                    "volume": float(r[7]),
                }
                for r in (rows or [])
            ]

        def load_coinbase(product_id: str) -> float | None:
            data = self._get_json(f"{COINBASE_URL}/products/{product_id}/ticker")
            return _to_float((data or {}).get("price"))

        def load_deriv_ratios(sym: str) -> dict[str, Any]:
            g_rows = self._get_json(
                f"{BINANCE_FAPI_URL}/futures/data/globalLongShortAccountRatio",
                {"symbol": sym, "period": "1h", "limit": 12},
            )
            tp_rows = self._get_json(
                f"{BINANCE_FAPI_URL}/futures/data/topLongShortPositionRatio",
                {"symbol": sym, "period": "1h", "limit": 12},
            )
            ta_rows = self._get_json(
                f"{BINANCE_FAPI_URL}/futures/data/topLongShortAccountRatio",
                {"symbol": sym, "period": "1h", "limit": 2},
            )
            tk_rows = self._get_json(
                f"{BINANCE_FAPI_URL}/futures/data/takerlongshortRatio",
                {"symbol": sym, "period": "1h", "limit": 12},
            )
            g_last = (g_rows or [{}])[-1]
            tp_last = (tp_rows or [{}])[-1]
            ta_last = (ta_rows or [{}])[-1]
            tk_last = (tk_rows or [{}])[-1]

            global_ratio = _to_float(g_last.get("longShortRatio"))
            top_pos_ratio = _to_float(tp_last.get("longShortRatio"))
            top_acc_ratio = _to_float(ta_last.get("longShortRatio"))
            taker_ratio = _to_float(tk_last.get("buySellRatio"))
            buy_vol = _to_float(tk_last.get("buyVol"))
            sell_vol = _to_float(tk_last.get("sellVol"))
            taker_buy_pct = (
                round(buy_vol / (buy_vol + sell_vol) * 100.0, 2)
                if buy_vol is not None and sell_vol is not None and (buy_vol + sell_vol) > 0
                else None
            )

            return {
                "symbol": sym,
                "asset": sym.replace("USDT", ""),
                "global_long_account_pct": round(float(g_last["longAccount"]) * 100.0, 2)
                if _to_float(g_last.get("longAccount")) is not None
                else None,
                "global_short_account_pct": round(float(g_last["shortAccount"]) * 100.0, 2)
                if _to_float(g_last.get("shortAccount")) is not None
                else None,
                "global_account_ratio": round(global_ratio, 3) if global_ratio is not None else None,
                "top_pos_long_pct": round(float(tp_last["longAccount"]) * 100.0, 2)
                if _to_float(tp_last.get("longAccount")) is not None
                else None,
                "top_pos_short_pct": round(float(tp_last["shortAccount"]) * 100.0, 2)
                if _to_float(tp_last.get("shortAccount")) is not None
                else None,
                "top_position_ratio": round(top_pos_ratio, 3) if top_pos_ratio is not None else None,
                "top_account_ratio": round(top_acc_ratio, 3) if top_acc_ratio is not None else None,
                "taker_buy_sell_ratio": round(taker_ratio, 3) if taker_ratio is not None else None,
                "taker_buy_pct": taker_buy_pct,
                "divergence": _smart_money_divergence(top_pos_ratio, global_ratio),
                "history": [
                    {
                        "timestamp": int(tp.get("timestamp") or 0),
                        "top_position_ratio": _to_float(tp.get("longShortRatio")),
                    }
                    for tp in (tp_rows or [])[-12:]
                ],
            }

        with ThreadPoolExecutor(max_workers=8) as pool:
            fut_tickers = pool.submit(load_tickers)
            fut_premium = pool.submit(load_premiums)
            fut_oi = {sym: pool.submit(load_oi, sym) for sym in CORE_SYMBOLS}
            fut_klines = {sym: pool.submit(load_kline_4h, sym) for sym in MINI_CHART_SYMBOLS}
            fut_cb_btc = pool.submit(load_coinbase, "BTC-USD")
            fut_cb_eth = pool.submit(load_coinbase, "ETH-USD")
            fut_derivs = {sym: pool.submit(load_deriv_ratios, sym) for sym in DERIVATIVE_SYMBOLS}

            tickers: dict[str, dict[str, Any]] = {}
            try:
                tickers = fut_tickers.result()
            except Exception:
                degraded.append("binance_spot")

            premiums: dict[str, dict[str, Any]] = {}
            try:
                premiums = fut_premium.result()
            except Exception:
                degraded.append("binance_futures_premium")

            oi_map: dict[str, dict[str, Any] | None] = {}
            for sym, fut in fut_oi.items():
                try:
                    oi_map[sym] = fut.result()
                except Exception:
                    oi_map[sym] = None
                    if "binance_futures_oi" not in degraded:
                        degraded.append("binance_futures_oi")

            klines_4h: dict[str, list[dict[str, Any]]] = {}
            for sym, fut in fut_klines.items():
                try:
                    klines_4h[sym] = fut.result()
                except Exception:
                    klines_4h[sym] = []
                    if "binance_klines_4h" not in degraded:
                        degraded.append("binance_klines_4h")

            cb_btc_price: float | None = None
            cb_eth_price: float | None = None
            try:
                cb_btc_price = fut_cb_btc.result()
            except Exception:
                degraded.append("coinbase_btc")
            try:
                cb_eth_price = fut_cb_eth.result()
            except Exception:
                degraded.append("coinbase_eth")

            derivs: dict[str, dict[str, Any]] = {}
            for sym, fut in fut_derivs.items():
                try:
                    derivs[sym] = fut.result()
                except Exception:
                    if "binance_futures_ratios" not in degraded:
                        degraded.append("binance_futures_ratios")

        # Breadth & cross ratios
        breadth_changes: list[float] = []
        for sym, row in tickers.items():
            if not sym.endswith("USDT"):
                continue
            base = sym[:-4]
            if base in STABLE_BASE_ASSETS or base.endswith(LEVERAGED_TOKEN_SUFFIXES):
                continue
            qvol = _to_float(row.get("quoteVolume"))
            chg = _to_float(row.get("priceChangePercent"))
            if qvol is not None and qvol >= 1_000_000.0 and chg is not None:
                breadth_changes.append(chg)

        advancers = sum(1 for c in breadth_changes if c > 0)
        decliners = sum(1 for c in breadth_changes if c < 0)
        breadth = {
            "total": len(breadth_changes),
            "advancers": advancers,
            "decliners": decliners,
            "adv_ratio_pct": round(advancers / len(breadth_changes) * 100.0, 1) if breadth_changes else None,
            "strong_gainers_5pct": sum(1 for c in breadth_changes if c >= 5.0),
            "sharp_losers_5pct": sum(1 for c in breadth_changes if c <= -5.0),
            "median_change_24h_pct": round(statistics.median(breadth_changes), 2) if breadth_changes else None,
        }

        cross_ratios = {
            "eth_btc": {
                "price": _to_float((tickers.get("ETHBTC") or {}).get("lastPrice")),
                "change_24h_pct": _to_float((tickers.get("ETHBTC") or {}).get("priceChangePercent")),
            },
            "sol_btc": {
                "price": _to_float((tickers.get("SOLBTC") or {}).get("lastPrice")),
                "change_24h_pct": _to_float((tickers.get("SOLBTC") or {}).get("priceChangePercent")),
            },
        }

        core_coins: list[dict[str, Any]] = []
        for sym in CORE_SYMBOLS:
            asset = sym[:-4]
            t = tickers.get(sym) or {}
            live_price = _to_float(t.get("lastPrice"))
            chg_24h = _to_float(t.get("priceChangePercent"))
            high_24h = _to_float(t.get("highPrice"))
            low_24h = _to_float(t.get("lowPrice"))
            vol_24h = _to_float(t.get("quoteVolume"))

            daily = self._local_daily_context(sym, live_price=live_price)
            prem = premiums.get(sym) or {}
            oi = oi_map.get(sym) or {}
            oi_chg = oi.get("oi_change_24h_pct")
            quad = classify_oi_quadrant(chg_24h, oi_chg)

            core_coins.append(
                {
                    "symbol": sym,
                    "asset": asset,
                    "name": ASSET_NAMES.get(asset, asset),
                    "price": daily["price"],
                    "change_24h_pct": round(chg_24h, 2) if chg_24h is not None else None,
                    "change_7d_pct": daily["change_7d_pct"],
                    "high_24h": high_24h,
                    "low_24h": low_24h,
                    "quote_volume_24h_usd": vol_24h,
                    "oi_usd": oi.get("oi_usd"),
                    "oi_change_24h_pct": oi_chg,
                    "oi_quadrant": quad,
                    "funding_8h_pct": prem.get("funding_8h_pct"),
                    "funding_interval_hours": prem.get("funding_interval_hours"),
                    "basis_bps": prem.get("basis_bps"),
                    "trend_state": daily["trend_state"],
                    "trend_label": daily["trend_label"],
                    "trend_tone": daily["trend_tone"],
                    "vs_sma50_pct": daily["vs_sma50_pct"],
                    "vs_sma200_pct": daily["vs_sma200_pct"],
                    "_fallback_points": daily["fallback_points"],
                }
            )

        coin_by_sym = {c["symbol"]: c for c in core_coins}
        cb_btc = compute_coinbase_premium(cb_btc_price, coin_by_sym["BTCUSDT"]["price"])
        cb_eth = compute_coinbase_premium(cb_eth_price, coin_by_sym["ETHUSDT"]["price"])
        cb_map = {"BTCUSDT": cb_btc, "ETHUSDT": cb_eth}

        mini_charts: list[dict[str, Any]] = []
        for sym in MINI_CHART_SYMBOLS:
            coin = coin_by_sym[sym]
            pts = klines_4h.get(sym) or coin["_fallback_points"]
            mini_charts.append(
                {
                    "symbol": sym,
                    "asset": coin["asset"],
                    "name": coin["name"],
                    "interval": "4h" if klines_4h.get(sym) else "1d",
                    "price": coin["price"],
                    "change_24h_pct": coin["change_24h_pct"],
                    "change_7d_pct": coin["change_7d_pct"],
                    "high_24h": coin["high_24h"],
                    "low_24h": coin["low_24h"],
                    "funding_8h_pct": coin["funding_8h_pct"],
                    "vs_sma50_pct": coin["vs_sma50_pct"],
                    "trend_label": coin["trend_label"],
                    "trend_tone": coin["trend_tone"],
                    "coinbase_premium": cb_map[sym],
                    "points": pts,
                }
            )

        for coin in core_coins:
            coin.pop("_fallback_points", None)

        # Merge coin OI/funding into derivatives summary for BTC/ETH/SOL
        derivatives_list: list[dict[str, Any]] = []
        for sym in DERIVATIVE_SYMBOLS:
            coin = coin_by_sym[sym]
            d = dict(derivs.get(sym) or {"symbol": sym, "asset": coin["asset"]})
            d["price"] = coin["price"]
            d["change_24h_pct"] = coin["change_24h_pct"]
            d["oi_usd"] = coin["oi_usd"]
            d["oi_change_24h_pct"] = coin["oi_change_24h_pct"]
            d["oi_quadrant"] = coin["oi_quadrant"]
            d["funding_8h_pct"] = coin["funding_8h_pct"]
            d["basis_bps"] = coin["basis_bps"]
            derivatives_list.append(d)

        result = {
            "core_coins": core_coins,
            "mini_charts": mini_charts,
            "breadth": breadth,
            "cross_ratios": cross_ratios,
            "coinbase_premium": {"btc": cb_btc, "eth": cb_eth},
            "derivatives": derivatives_list,
            "degraded_sources": degraded,
        }
        with self._lock:
            self._market_cache = (now, result)
        return result

    def _fetch_macro_section(self, *, refresh: bool) -> dict[str, Any]:
        now = time.monotonic()
        if not refresh:
            with self._lock:
                if self._macro_cache is not None and (now - self._macro_cache[0]) < MACRO_TTL_SECONDS:
                    return self._macro_cache[1]

        degraded: list[str] = []

        def load_global() -> dict[str, Any]:
            payload = self._get_json(COINGECKO_GLOBAL_URL)
            data = (payload or {}).get("data") or {}
            mcap = (data.get("total_market_cap") or {}).get("usd")
            vol = (data.get("total_volume") or {}).get("usd")
            pct = data.get("market_cap_percentage") or {}
            return {
                "total_market_cap_usd": _to_float(mcap),
                "market_cap_change_24h_pct": _to_float(data.get("market_cap_change_percentage_24h_usd")),
                "total_volume_24h_usd": _to_float(vol),
                "btc_dominance_pct": round(float(pct["btc"]), 2) if _to_float(pct.get("btc")) is not None else None,
                "eth_dominance_pct": round(float(pct["eth"]), 2) if _to_float(pct.get("eth")) is not None else None,
                "usdt_dominance_pct": round(float(pct["usdt"]), 2) if _to_float(pct.get("usdt")) is not None else None,
            }

        def load_fng() -> dict[str, Any]:
            payload = self._get_json(ALTERNATIVE_FNG_URL, {"limit": 30})
            rows = (payload or {}).get("data") or []
            parsed = []
            for row in rows:
                v = _to_float(row.get("value"))
                ts = _to_float(row.get("timestamp"))
                if v is not None and ts is not None:
                    parsed.append(
                        {
                            "value": int(round(v)),
                            "classification": row.get("value_classification") or "",
                            "timestamp": int(ts),
                        }
                    )
            latest = parsed[0] if parsed else None
            val = latest["value"] if latest else None
            cls = latest["classification"] if latest else None
            return {
                "value": val,
                "classification": cls,
                "label_zh": _fng_label_zh(val, cls),
                "yesterday": parsed[1]["value"] if len(parsed) > 1 else None,
                "last_week": parsed[7]["value"] if len(parsed) > 7 else None,
                "last_month": parsed[-1]["value"] if len(parsed) > 1 else None,
                "history": list(reversed(parsed)),
            }

        def load_stablecoins() -> dict[str, Any]:
            payload = self._get_json(DEFILLAMA_STABLECOINS_URL, {"includePrices": "false"})
            assets = (payload or {}).get("peggedAssets") or []
            total_now = 0.0
            total_7d = 0.0
            total_30d = 0.0
            usdt_usd = 0.0
            usdc_usd = 0.0
            for asset in assets:
                if asset.get("pegType") != "peggedUSD":
                    continue
                cur = _to_float((asset.get("circulating") or {}).get("peggedUSD")) or 0.0
                prev_w = _to_float((asset.get("circulatingPrevWeek") or {}).get("peggedUSD"))
                prev_m = _to_float((asset.get("circulatingPrevMonth") or {}).get("peggedUSD"))
                total_now += cur
                total_7d += prev_w if prev_w is not None else cur
                total_30d += prev_m if prev_m is not None else cur
                sym = str(asset.get("symbol") or "").upper()
                if sym == "USDT":
                    usdt_usd += cur
                elif sym == "USDC":
                    usdc_usd += cur

            chg_7d = total_now - total_7d
            chg_30d = total_now - total_30d
            return {
                "total_usd": total_now if total_now > 0 else None,
                "change_7d_usd": chg_7d if total_now > 0 else None,
                "change_7d_pct": round(chg_7d / total_7d * 100.0, 2) if total_7d > 0 else None,
                "change_30d_usd": chg_30d if total_now > 0 else None,
                "change_30d_pct": round(chg_30d / total_30d * 100.0, 2) if total_30d > 0 else None,
                "usdt_usd": usdt_usd or None,
                "usdc_usd": usdc_usd or None,
            }

        with ThreadPoolExecutor(max_workers=4) as pool:
            fut_global = pool.submit(load_global)
            fut_fng = pool.submit(load_fng)
            fut_stables = pool.submit(load_stablecoins)
            fut_alt = pool.submit(compute_local_altcoin_season, self.market_data_dir)

            try:
                global_data = fut_global.result()
            except Exception:
                degraded.append("coingecko_global")
                global_data = {}

            try:
                fng_data = fut_fng.result()
            except Exception:
                degraded.append("alternative_fng")
                fng_data = {"value": None, "label_zh": "暂不可用", "history": []}

            try:
                stables_data = fut_stables.result()
            except Exception:
                degraded.append("defillama_stablecoins")
                stables_data = {}

            alt_season = fut_alt.result()

        result = {
            "global": global_data,
            "fear_greed": fng_data,
            "stablecoins": stables_data,
            "altcoin_season": alt_season,
            "degraded_sources": degraded,
        }
        with self._lock:
            self._macro_cache = (now, result)
        return result

    def _fetch_news_section(self, *, refresh: bool) -> dict[str, Any]:
        now = time.monotonic()
        if not refresh:
            with self._lock:
                if self._news_cache is not None and (now - self._news_cache[0]) < NEWS_TTL_SECONDS:
                    return self._news_cache[1]

        degraded: list[str] = []
        raw_items: list[dict[str, Any]] = []

        def load_feed(feed: tuple[str, str, str]) -> list[dict[str, Any]]:
            source, lang, url = feed
            xml_text = self._get_text(url)
            return parse_feed_xml(xml_text, source=source, lang=lang, limit=18)

        with ThreadPoolExecutor(max_workers=len(RSS_FEEDS)) as pool:
            futs = {pool.submit(load_feed, feed): feed[0] for feed in RSS_FEEDS}
            for fut, source_name in futs.items():
                try:
                    raw_items.extend(fut.result())
                except Exception:
                    degraded.append(f"rss:{source_name}")

        raw_items.sort(key=lambda item: int(item.get("published_ts") or 0), reverse=True)
        seen_keys: set[str] = set()
        deduped: list[dict[str, Any]] = []
        for item in raw_items:
            key = _normalize_headline_key(item["title"])
            if key and key in seen_keys:
                continue
            if key:
                seen_keys.add(key)
            deduped.append(item)
            if len(deduped) >= 80:
                break

        result = {
            "updated_at": _now_iso(),
            "sources_total": len(RSS_FEEDS),
            "sources_ok": len(RSS_FEEDS) - len(degraded),
            "items": deduped,
            "degraded_sources": degraded,
        }
        with self._lock:
            self._news_cache = (now, result)
        return result

    def _offline_overview(self) -> dict[str, Any]:
        snapshot = self._load_snapshot()
        workbench = _build_local_workbench_signals(self.scanner_data_dir)
        if snapshot is not None:
            out = dict(snapshot)
            out["stale"] = True
            out["source_mode"] = "snapshot"
            out["workbench"] = workbench
            return out

        core_coins: list[dict[str, Any]] = []
        mini_charts: list[dict[str, Any]] = []
        for sym in CORE_SYMBOLS:
            asset = sym[:-4]
            daily = self._local_daily_context(sym)
            coin = {
                "symbol": sym,
                "asset": asset,
                "name": ASSET_NAMES.get(asset, asset),
                "price": daily["price"],
                "change_24h_pct": None,
                "change_7d_pct": daily["change_7d_pct"],
                "high_24h": None,
                "low_24h": None,
                "quote_volume_24h_usd": None,
                "oi_usd": None,
                "oi_change_24h_pct": None,
                "oi_quadrant": classify_oi_quadrant(None, None),
                "funding_8h_pct": None,
                "funding_interval_hours": None,
                "basis_bps": None,
                "trend_state": daily["trend_state"],
                "trend_label": daily["trend_label"],
                "trend_tone": daily["trend_tone"],
                "vs_sma50_pct": daily["vs_sma50_pct"],
                "vs_sma200_pct": daily["vs_sma200_pct"],
            }
            core_coins.append(coin)
            if sym in MINI_CHART_SYMBOLS:
                mini_charts.append(
                    {
                        "symbol": sym,
                        "asset": asset,
                        "name": coin["name"],
                        "interval": "1d",
                        "price": coin["price"],
                        "change_24h_pct": None,
                        "change_7d_pct": coin["change_7d_pct"],
                        "high_24h": None,
                        "low_24h": None,
                        "funding_8h_pct": None,
                        "vs_sma50_pct": coin["vs_sma50_pct"],
                        "trend_label": coin["trend_label"],
                        "trend_tone": coin["trend_tone"],
                        "coinbase_premium": compute_coinbase_premium(None, coin["price"]),
                        "points": daily["fallback_points"],
                    }
                )

        alt_season = compute_local_altcoin_season(self.market_data_dir)
        macro = {
            "global": {},
            "fear_greed": {"value": None, "label_zh": "离线模式", "history": []},
            "stablecoins": {},
            "altcoin_season": alt_season,
            "breadth": {},
            "cross_ratios": {},
            "coinbase_premium": {
                "btc": compute_coinbase_premium(None, core_coins[0]["price"]),
                "eth": compute_coinbase_premium(None, core_coins[1]["price"]),
            },
        }
        regime = compute_market_regime(
            btc_coin=core_coins[0],
            breadth={},
            macro=macro,
            btc_deriv=None,
            coinbase_btc=None,
        )
        return {
            "updated_at": _now_iso(),
            "stale": True,
            "source_mode": "offline",
            "degraded_sources": ["offline_mode"],
            "regime": regime,
            "mini_charts": mini_charts,
            "macro": macro,
            "core_coins": core_coins,
            "derivatives": [
                {
                    "symbol": s,
                    "asset": s[:-4],
                    "price": next((c["price"] for c in core_coins if c["symbol"] == s), None),
                    "change_24h_pct": None,
                    "oi_usd": None,
                    "oi_change_24h_pct": None,
                    "oi_quadrant": classify_oi_quadrant(None, None),
                    "funding_8h_pct": None,
                    "basis_bps": None,
                    "divergence": _smart_money_divergence(None, None),
                    "history": [],
                }
                for s in DERIVATIVE_SYMBOLS
            ],
            "news": {
                "updated_at": _now_iso(),
                "sources_total": len(RSS_FEEDS),
                "sources_ok": 0,
                "total": 0,
                "items": [],
            },
            "workbench": workbench,
        }

    def get_news(
        self,
        *,
        refresh: bool = False,
        live: bool = True,
        lang: str = "all",
        important_only: bool = False,
        category: str | None = None,
        limit: int = 40,
    ) -> dict[str, Any]:
        if not live:
            snapshot = self._load_snapshot()
            raw_news = (snapshot or {}).get("news") or {
                "updated_at": _now_iso(),
                "sources_total": len(RSS_FEEDS),
                "sources_ok": 0,
                "items": [],
                "degraded_sources": ["offline_mode"],
            }
        else:
            raw_news = self._fetch_news_section(refresh=refresh)

        items = list(raw_news.get("items") or [])
        if lang in {"zh", "en"}:
            items = [i for i in items if i.get("lang") == lang]
        if important_only:
            items = [i for i in items if i.get("important")]
        if category and category != "all":
            items = [i for i in items if i.get("category") == category]

        sliced = items[:limit]
        return {
            "updated_at": raw_news.get("updated_at") or _now_iso(),
            "sources_total": raw_news.get("sources_total", len(RSS_FEEDS)),
            "sources_ok": raw_news.get("sources_ok", 0),
            "total": len(items),
            "items": sliced,
            "degraded_sources": raw_news.get("degraded_sources", []),
        }

    def _cached_workbench(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if self._workbench_cache is not None and (now - self._workbench_cache[0]) < 30.0:
                return dict(self._workbench_cache[1])
        wb = _build_local_workbench_signals(self.scanner_data_dir)
        with self._lock:
            self._workbench_cache = (now, wb)
        return dict(wb)

    def _trigger_bg_overview_refresh(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        with self._lock:
            if self._bg_refreshing:
                return
            self._bg_refreshing = True

        def _worker() -> None:
            try:
                self.get_overview(refresh=True, live=True)
            except Exception:
                pass
            finally:
                with self._lock:
                    self._bg_refreshing = False

        threading.Thread(target=_worker, name="cryptome-ov-swr", daemon=True).start()

    def get_overview(
        self,
        *,
        refresh: bool = False,
        live: bool = True,
        news_lang: str = "all",
        important_only: bool = False,
    ) -> dict[str, Any]:
        if not live:
            payload = self._offline_overview()
            if news_lang in {"zh", "en"} or important_only:
                filtered = self.get_news(
                    live=False,
                    lang=news_lang,
                    important_only=important_only,
                    limit=60,
                )
                payload["news"] = filtered
            return payload

        if not refresh:
            now_m = time.monotonic()
            with self._lock:
                cached_full = self._last_full_payload
            if cached_full is not None:
                ts_m, cached_payload = cached_full
                if (now_m - ts_m) >= MARKET_TTL_SECONDS:
                    self._trigger_bg_overview_refresh()
                out = dict(cached_payload)
                out["workbench"] = self._cached_workbench()
                if news_lang in {"zh", "en"} or important_only:
                    out["news"] = self.get_news(
                        refresh=False,
                        live=True,
                        lang=news_lang,
                        important_only=important_only,
                        limit=60,
                    )
                return out

            disk_snap = self._load_snapshot()
            if disk_snap is not None:
                with self._lock:
                    self._last_full_payload = (0.0, disk_snap)
                self._trigger_bg_overview_refresh()
                out = dict(disk_snap)
                out["workbench"] = self._cached_workbench()
                if news_lang in {"zh", "en"} or important_only:
                    out["news"] = self.get_news(
                        refresh=False,
                        live=False,
                        lang=news_lang,
                        important_only=important_only,
                        limit=60,
                    )
                return out

        with ThreadPoolExecutor(max_workers=4) as pool:
            fut_market = pool.submit(self._fetch_market_section, refresh=refresh)
            fut_macro = pool.submit(self._fetch_macro_section, refresh=refresh)
            fut_news = pool.submit(self._fetch_news_section, refresh=refresh)
            fut_wb = pool.submit(self._cached_workbench)

            market = fut_market.result()
            macro_sec = fut_macro.result()
            news_sec = fut_news.result()
            workbench = fut_wb.result()

        degraded = list(
            dict.fromkeys(
                [
                    *(market.get("degraded_sources") or []),
                    *(macro_sec.get("degraded_sources") or []),
                    *(news_sec.get("degraded_sources") or []),
                ]
            )
        )

        # If every primary live market source failed, fall back to saved snapshot if available
        if "binance_spot" in degraded and not any(
            c.get("change_24h_pct") is not None for c in market["core_coins"]
        ):
            snap = self._load_snapshot()
            if snap is not None:
                out = dict(snap)
                out["stale"] = True
                out["source_mode"] = "snapshot_fallback"
                out["degraded_sources"] = degraded
                out["workbench"] = workbench
                return out

        core_coins = market["core_coins"]
        btc_coin = next((c for c in core_coins if c["symbol"] == "BTCUSDT"), None)
        btc_deriv = next((d for d in market["derivatives"] if d["symbol"] == "BTCUSDT"), None)
        coinbase_btc = (market.get("coinbase_premium") or {}).get("btc")

        macro = {
            "global": macro_sec["global"],
            "fear_greed": macro_sec["fear_greed"],
            "stablecoins": macro_sec["stablecoins"],
            "altcoin_season": macro_sec["altcoin_season"],
            "breadth": market["breadth"],
            "cross_ratios": market["cross_ratios"],
            "coinbase_premium": market["coinbase_premium"],
        }

        regime = compute_market_regime(
            btc_coin=btc_coin,
            breadth=market["breadth"],
            macro=macro,
            btc_deriv=btc_deriv,
            coinbase_btc=coinbase_btc,
        )

        full_payload = {
            "updated_at": _now_iso(),
            "stale": bool(degraded),
            "source_mode": "live" if not degraded else "partial_live",
            "degraded_sources": degraded,
            "regime": regime,
            "mini_charts": market["mini_charts"],
            "macro": macro,
            "core_coins": core_coins,
            "derivatives": market["derivatives"],
            "news": {
                "updated_at": news_sec["updated_at"],
                "sources_total": news_sec["sources_total"],
                "sources_ok": news_sec["sources_ok"],
                "total": len(news_sec["items"]),
                "items": news_sec["items"][:60],
            },
            "workbench": workbench,
        }
        self._save_snapshot(full_payload)
        with self._lock:
            self._last_full_payload = (time.monotonic(), dict(full_payload))

        if news_lang in {"zh", "en"} or important_only:
            full_payload["news"] = self.get_news(
                refresh=False,
                live=True,
                lang=news_lang,
                important_only=important_only,
                limit=60,
            )
        return full_payload
