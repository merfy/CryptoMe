"""扫描器全部可调参数。

口径来源见 docs/01-动量扫描器.md。视频里作者口述前后不一致的地方，这里按
截图里的实际界面取值作为默认值，并全部做成可配置项。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

# --------------------------------------------------------------------------
# 网络
# --------------------------------------------------------------------------

BINANCE_BASE_URL = "https://api.binance.com"
# USDⓈ-M 永续。只用于 VETO_LEVERAGE（OI / 资金费率），不需要 API Key。
BINANCE_FUTURES_BASE_URL = "https://fapi.binance.com"
COINGECKO_BASE_URL = "https://api.coingecko.com/api/v3"

HTTP_TIMEOUT_SECONDS = 15.0
HTTP_MAX_RETRIES = 4
HTTP_BACKOFF_SECONDS = 1.5

# CoinGecko 免费额度约 30 次/分钟，请求之间留出间隔。
COINGECKO_MIN_INTERVAL_SECONDS = 2.0

# TypeSafe System One（Jev）：给候选打语义标签用，不是行情源。key 只从环境变量读，
# 和 CoinGecko 一样绝不落进仓库。判别比行情慢（实测单次约 1~4 秒），所以超时给宽些。
TYPESAFE_BASE_URL = "https://api.typesafe.ai/v1/systemone"
TYPESAFE_MODEL = "jev-latest"
TYPESAFE_TIMEOUT_SECONDS = 60.0


# --------------------------------------------------------------------------
# 候选池
# --------------------------------------------------------------------------

QUOTE_ASSET = "USDT"

# 杠杆代币和稳定币不是「有动量的币」，进候选池只会污染结果。
LEVERAGED_TOKEN_SUFFIXES = ("UP", "DOWN", "BULL", "BEAR")
STABLE_BASE_ASSETS = frozenset(
    {
        "USDC", "FDUSD", "TUSD", "USDP", "BUSD", "DAI", "USDD", "USDE",
        "AEUR", "EUR", "EURI", "GBP", "TRY", "BRL", "ARS", "JPY", "ZAR",
        "USD1", "XUSD", "USDS", "PYUSD",
    }
)

# 代币化股票 / 杠杆 ETF（bStocks 等）也不是「有动量的币」：它们涨跌跟的是美股，
# 不是加密叙事，进池只会挤掉真正该看的币（见 docs/01-动量扫描器.md 19.4）。
# exchangeInfo 里没有任何字段能区分它们（permissions 对所有交易对都是空数组），
# 只能按 CoinGecko 的**已自证身份的 coin id** 判定；不能按 baseAsset 匹配，
# 因为同一个符号在 CoinGecko 可能既有真币也有代币化股票（CFX → conflux-token /
# cf-industries-xstock），按符号匹配会误杀。
#
# 这两组关键词是照着 2026-10-07 的现货池实测过的：486 个已映射 baseAsset 里命中
# 87 个，没有误伤任何真币（CFX/CVX/ONDO/PAXG 都干净）。
TOKENIZED_ASSET_NAME_KEYWORDS = (
    "tokenized stock",
    "tokenized etf",
    "tokenized equity",
    "tokenized exchange-traded",
)
TOKENIZED_ASSET_ID_KEYWORDS = (
    "tokenized-stock",
    "tokenized-etf",
    "bstocks",  # Binance bStocks
    "xstock",  # xStocks
    "dinari",  # Dinari dShares
    "ondo-tokenized",  # Ondo 的代币化产品
)


def is_tokenized_asset(name: str, coin_id: str) -> bool:
    """这个资产是不是代币化股票 / 杠杆 ETF。

    扫描侧传的是**已经自证身份的 coin id**；回测侧传的是快照里记下来的 name /
    coingecko_id。两处共用同一个判据，所以历史语料和实时扫描不会各说各话。

    注意不能拿 baseAsset 去判：同一个符号可能既有真币也有代币化股票
    （`CFX` → `conflux-token` / `cf-industries-xstock`），按符号过滤会误杀。
    """
    if any(key in (name or "").lower() for key in TOKENIZED_ASSET_NAME_KEYWORDS):
        return True
    return any(key in (coin_id or "").lower() for key in TOKENIZED_ASSET_ID_KEYWORDS)


# --------------------------------------------------------------------------
# 粗筛：一整轮扫描只做一次全市场请求，先把绝大多数币筛掉
# --------------------------------------------------------------------------

PRESCREEN_MIN_CHANGE_PCT = 10.0


# --------------------------------------------------------------------------
# 指标口径
# --------------------------------------------------------------------------

# 滚动窗口：24 小时 = 24 根 1h K 线
ROLLING_WINDOW_HOURS = 24

# RVOL50 的分母口径，两种解释都说得通，用基准快照回归确定：
#   "day"  -> 最近 24h 成交量 / 过去 50 天平均每 24h 成交量（按作者口述）
#   "hour" -> 最近 1h 成交量  / 过去 50 小时平均每 1h 成交量（按界面文案口径）
RVOL_BASIS = os.environ.get("RVOL_BASIS", "day")
RVOL_WINDOW = 50


# --------------------------------------------------------------------------
# 「Ross Crypto 6 条」里的 5 个可量化条件（第 3 条催化剂走 AI 模块）
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Condition:
    key: str
    label: str
    threshold_text: str


CONDITIONS = (
    Condition("change_24h_pct", "24h涨幅", ">=10%"),
    Condition("rvol50", "RVOL50", ">=3x"),
    Condition("market_cap_usd", "流通市值", "10,000,000~10,000,000,000 USD"),
    Condition("quote_volume_24h_usd", "24h成交额", ">=10,000,000 USD"),
    Condition("rel_strength_pp", "相对BTC强度", ">=5 个百分点"),
)

MIN_CHANGE_24H_PCT = 10.0
MIN_RVOL50 = 3.0
MIN_MARKET_CAP_USD = 10_000_000.0
MAX_MARKET_CAP_USD = 10_000_000_000.0
MIN_QUOTE_VOLUME_24H_USD = 10_000_000.0
MIN_REL_STRENGTH_PP = 5.0

TIER_STRONG = "强势候选"
TIER_WATCH = "观察候选"
TIER_STRONG_SCORE = 5
TIER_WATCH_SCORE = 4


# --------------------------------------------------------------------------
# 一票否决 V2（8 条）
# --------------------------------------------------------------------------

VETO_UNLOCK = "VETO_UNLOCK"
VETO_VOLUME_QUALITY = "VETO_VOLUME_QUALITY"
VETO_LIQUIDITY = "VETO_LIQUIDITY"
VETO_DISTRIBUTION = "VETO_DISTRIBUTION"
VETO_LEVERAGE = "VETO_LEVERAGE"
VETO_SECURITY = "VETO_SECURITY"
VETO_RUMOR_STRUCTURE = "VETO_RUMOR_STRUCTURE"
VETO_DATA_QUALITY = "VETO_DATA_QUALITY"

# 观察项：照常计算、照常写进快照和回测，但不算「一票否决」，不参与等级判定。
# VETO_DISTRIBUTION 在 83 个样本的回测里命中组与未命中组已经没有差别
# （命中 -1.42% vs 未命中 -2.09%，见 docs/01-动量扫描器.md 15.5），
# 所以从否决项降级成观察项——继续测量它，但不再当成「这条币有问题」的结论。
ADVISORY_VETO_CODES = frozenset({VETO_DISTRIBUTION})

# 1 重大解锁
UNLOCK_7D_MAX_PCT_OF_FLOAT = 5.0
UNLOCK_30D_MAX_PCT_OF_FLOAT = 10.0

# 2 成交量可信度
MIN_TRUSTED_VOLUME_SHARE = 0.35
MAX_LOW_QUALITY_VOLUME_SHARE = 0.50

# 3 盘口 / 滑点
MAX_BID_ASK_SPREAD_PCT = 0.005
MAX_PLANNED_SLIPPAGE_PCT = 0.01

# 4 派发结构：命中 2 项及以上即否决
DISTRIBUTION_MIN_HITS = 2
UPPER_SHADOW_RATIO_THRESHOLD = 0.5
UPPER_SHADOW_MIN_HITS = 2
VOLUME_STALL_RATIO_THRESHOLD = 1.5
# 「爆量滞涨」里「滞涨」的判定：放量了但这一小时的涨幅不超过这个值。
VOLUME_STALL_MAX_GAIN = 0.003
VOLUME_STALL_MIN_HITS = 2
FAKE_BREAKOUT_LOOKBACK_HOURS = 24

# 5 杠杆极度拥挤
OI_CHANGE_24H_MIN_PCT = 50.0
FUNDING_8H_MIN_PCT = 0.10

# 现货深度取证用的计划仓位规模（USDT）
DEPTH_PROBE_NOTIONAL_USD = 10_000.0

# 交易成本：回测和入场计划共用同一套假设。现货 taker 单边 0.1%；市价单的滑点
# 按 0.05% 保守估（小市值币实际更差，这也是「挂限价」在回测里更划算的原因之一）。
TAKER_FEE_PCT = 0.1
SLIPPAGE_PCT = 0.05

# 入场计划 / 仓位（docs 34）。这几个是「不知道账户口径时的起点」，界面上会写明，
# 不是调优结果——净值、单笔风险、止损距离都要按自己的账本来改。
PLAN_EQUITY_USD = 100_000.0
PLAN_RISK_PER_TRADE_PCT = 0.5
PLAN_MAX_POSITION_PCT = 10.0
PLAN_MAX_POSITIONS = 3
# 止损距离。起点理由：强势候选 T0 之后的盘中最低（中位）是 -7.8%，而分批建仓的
# 均价大约在 T0 的 -2.7%，换成从均价算是 -5.2%。8% 留了一档余量，但**没有调优过**。
PLAN_STOP_LOSS_PCT = 8.0

# 打标签（docs 36）：Jev 的判别是**语义**的，所以状态里要带一段扫描之前的走势
# 描述——只看「涨了 41%」这个数字，模型分不出「垂直拉升」和「沿均线爬了三天」。
LABEL_LOOKBACK_HOURS = 48
# 并发请求数。实测单次约 1~4 秒，串行跑 400 多个候选要十几分钟；对方有速率限制
# （429 会退避重试），所以别开太大。
LABEL_WORKERS = 4

# 可信交易所白名单（第 2 条的判定依据）
TRUSTED_EXCHANGES = frozenset(
    {
        "binance", "binance_us", "htx", "huobi", "okx", "okex", "gate",
        "gate_io", "bitget", "bybit", "coinbase", "coinbase_exchange",
        "kraken", "upbit", "bithumb", "kucoin", "crypto_com", "hashkey",
        "osl", "coinhako",
    }
)


# --------------------------------------------------------------------------
# 运行参数
# --------------------------------------------------------------------------

# 精算阶段最多处理多少个候选（防止粗筛在极端行情下放过几百个币）
MAX_FULL_COMPUTE = 60

# 1h K 线：Binance 单次上限 1000 根，需要翻页才能拿到 50 天
KLINE_PAGE_LIMIT = 1000

# 历史回归的粗筛要逐个币取 K 线（全市场约 490 次请求，串行要 5~8 分钟）。
# 并发只用于这条路径；按 8 并发估算约 1300 weight/分钟，远低于 Binance 的 6000。
PRESCREEN_WORKERS = 8

# 符号撞名时，向 CoinGecko 查「这个 coin 在 Binance 以哪个 baseAsset 交易」的批大小。
# 实测 50 个 id 一次请求即可返回完整结果；再大容易撞上 nginx 的 414 URI Too Long。
MAPPING_BATCH_SIZE = 50


@dataclass
class Settings:
    rvol_basis: str = RVOL_BASIS
    prescreen_min_change_pct: float = PRESCREEN_MIN_CHANGE_PCT
    prescreen_workers: int = PRESCREEN_WORKERS
    max_full_compute: int = MAX_FULL_COMPUTE
    use_coingecko: bool = True
    coingecko_api_key: str | None = field(
        default_factory=lambda: os.environ.get("COINGECKO_API_KEY") or None
    )
    typesafe_api_key: str | None = field(
        default_factory=lambda: os.environ.get("TYPESAFE_API_KEY") or None
    )
    proxy: str | None = field(default_factory=lambda: os.environ.get("HTTPS_PROXY") or None)

    def candles_needed(self) -> int:
        """RVOL50 需要的历史 1h K 线根数（含滚动窗口那一天）。"""
        if self.rvol_basis == "day":
            return (RVOL_WINDOW + 1) * ROLLING_WINDOW_HOURS
        return RVOL_WINDOW + ROLLING_WINDOW_HOURS
