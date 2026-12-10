"""单币技术面（docs/03）的全部可调参数。

文档第 4.6 节的参数表在这里落成常量：状态层 / 入场层 / 出场层的阈值、成本
口径、仓位口径、币池、参数网格。**默认值就是文档里预注册的那一套** —— 第 2.2
节的规矩是「规则先写死，再跑数据」，所以看到回测结果之前不许改这里的数字。

成本与仓位口径直接沿用扫描器（docs/01 第 34 节），这样两个模块算出来的
「一笔交易赚多少」是同一个尺子。
"""

from __future__ import annotations

from pathlib import Path

from crypto_core.paths import MARKET_DATA_DIR as _MARKET_DATA_DIR, TA_DATA_DIR as _TA_DATA_DIR

# --------------------------------------------------------------------------
# 数据源
# --------------------------------------------------------------------------

# 历史 K 线走 data.binance.vision 的公开归档，不走 api.binance.com。
# 理由是实测：本机到 api.binance.com 返回 HTTP 000（不通），而归档站通。
# 归档文件是 `…/monthly/klines/<SYMBOL>/<INTERVAL>/<SYMBOL>-<INTERVAL>-<YYYY-MM>.zip`，
# 里面是同一套 12 列 K 线 CSV，不需要 API Key。
VISION_BASE_URL = "https://data.binance.vision"
VISION_MARKET = "spot"  # 现货。本模块不做空，永续口径的资金费问题留在模块外（8.3）

HTTP_TIMEOUT_SECONDS = 30.0
HTTP_MAX_RETRIES = 4
HTTP_BACKOFF_SECONDS = 1.5
DOWNLOAD_WORKERS = 6

# 归档有 1~2 天延迟，最近这几天用日度文件补；日度文件 404 记进 missing，
# 不当成错误（那几天本来就可能还没归档）。
DAILY_TAIL_DAYS = 3

MARKET_DATA_DIR = _MARKET_DATA_DIR
DATA_DIR = _TA_DATA_DIR

# --------------------------------------------------------------------------
# 周期
# --------------------------------------------------------------------------

SINGLE_INTERVAL = "1d"
DAY_MS = 86_400_000

# --------------------------------------------------------------------------
# 状态层（文档 4.1）
# --------------------------------------------------------------------------

REGIME_MA_LONG_BARS = 210      # 30 周
REGIME_SLOPE_BARS = 20         # 斜率回看
REGIME_MIN_HISTORY_BARS = 230  # MA(210) + 斜率回看(20)
REGIME_RS_LOOKBACK_BARS = 90   # 只记录，不拦截
REGIME_RS_BENCHMARK = "BTCUSDT"

STATE_UP = "上升"
STATE_BASE = "筑底"
STATE_DISTRIBUTION = "派发"
STATE_DOWN = "下跌"
STATE_UNKNOWN = "未知"

# --------------------------------------------------------------------------
# 入场层（文档 4.2）—— 唐奇安通道不含当前 bar
# --------------------------------------------------------------------------

ENTRY_DONCHIAN_BARS = 20

# --------------------------------------------------------------------------
# 出场层（文档 4.3）—— 追踪止损，无固定止盈
# --------------------------------------------------------------------------

EXIT_ATR_BARS = 20
EXIT_STOP_ATR_MULT = 2.0   # 初始止损
EXIT_TRAIL_ATR_MULT = 3.0  # 追踪止损
# 追踪止损的回看窗口，独立于入场通道长度。文档 4.3 的追踪公式写死的是
# `max(close[t-20 .. t-1]) - 3.0 × atr[t]`，那个 20 是出场层自己的数，不该跟着
# 6.3 节把 `ENTRY_DONCHIAN_BARS` 改成 55 一起被改掉。
EXIT_TRAIL_LOOKBACK_BARS = 20

EXIT_TRAIL_STOP = "trail_stop"
EXIT_OPEN_AT_END = "open_at_end"  # 数据走完还没被打掉，按最后一根收盘结算

# --------------------------------------------------------------------------
# 成本（沿用扫描器口径，docs/01 第 34 节）
# --------------------------------------------------------------------------

TAKER_FEE_PCT = 0.1
SLIPPAGE_PCT = 0.05
# 一个来回付两次单边成本；回测与展示共用这一个数。
ROUND_TRIP_COST_PCT = 2 * (TAKER_FEE_PCT + SLIPPAGE_PCT)

# --------------------------------------------------------------------------
# 仓位（沿用扫描器的风险预算口径，docs/01 第 34 节）
# --------------------------------------------------------------------------

PLAN_EQUITY_USD = 100_000.0
PLAN_RISK_PER_TRADE_PCT = 0.5
PLAN_MAX_POSITION_PCT = 10.0
PLAN_MAX_POSITIONS = 3
DEPTH_PROBE_NOTIONAL_USD = 10_000.0

# --------------------------------------------------------------------------
# 不交易条件（文档 4.5）
# --------------------------------------------------------------------------

VETO_REGIME_NOT_UP = "REGIME_NOT_UP"
VETO_INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
VETO_DATA_GAP = "DATA_GAP"
VETO_ILLIQUID = "ILLIQUID"
VETO_NOT_ELIGIBLE = "NOT_ELIGIBLE"

MIN_QUOTE_VOLUME_24H_USD = 10_000_000.0
MAX_DATA_GAP_RATIO = 0.005

# 稳定币锚定对与杠杆代币不是「有动量的币」，符号层面就能认出来。
LEVERAGED_TOKEN_SUFFIXES = ("UP", "DOWN", "BULL", "BEAR")
STABLE_BASE_ASSETS = frozenset(
    {
        "USDC", "FDUSD", "TUSD", "USDP", "BUSD", "DAI", "USDD", "USDE",
        "AEUR", "EUR", "EURI", "GBP", "TRY", "BRL", "ARS", "JPY", "ZAR",
        "USD1", "XUSD", "USDS", "PYUSD",
    }
)

# 代币化股票 / 杠杆 ETF（bStocks 等）只能按 CoinGecko 的**已自证身份的 coin id**
# 判定，不能按 baseAsset 匹配：同一个符号可能既有真币也有代币化股票
# （CFX → conflux-token / cf-industries-xstock），按符号匹配会误杀。
# 关键词表照抄扫描器 settings，两边口径一致。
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
    """这个资产是不是代币化股票 / 杠杆 ETF。判据与扫描器完全一致。"""
    if any(key in (name or "").lower() for key in TOKENIZED_ASSET_NAME_KEYWORDS):
        return True
    return any(key in (coin_id or "").lower() for key in TOKENIZED_ASSET_ID_KEYWORDS)


def is_excluded_symbol(symbol: str) -> bool:
    """光看交易对符号就能判掉的「不是加密资产」：稳定币锚定对、杠杆代币。

    代币化股票只靠符号认不出来（要 CoinGecko 的 coin id），所以本模块在符号层面
    只能挡住这两类；调用方拿到 name / coin_id 时再用 ``is_tokenized_asset`` 补一刀。
    """
    base = (symbol or "").upper()
    for quote in ("USDT", "USDC", "FDUSD", "BTC", "ETH", "BNB"):
        if base.endswith(quote) and len(base) > len(quote):
            base = base[: -len(quote)]
            break
    if base in STABLE_BASE_ASSETS:
        return True
    return base.endswith(LEVERAGED_TOKEN_SUFFIXES) or base.endswith("BULL")


# --------------------------------------------------------------------------
# 规则版本与参数快照
# --------------------------------------------------------------------------

# 改规则就要改它。快照落盘必须带上，否则半年后回看这份信号还原不出当时的口径
# （扫描器在这一点上吃过亏，见 docs/01 第 25 节）。
RULE_VERSION = "v0.1"

DEFAULT_PARAMS = {
    "REGIME_MA_LONG_BARS": REGIME_MA_LONG_BARS,
    "REGIME_SLOPE_BARS": REGIME_SLOPE_BARS,
    "REGIME_MIN_HISTORY_BARS": REGIME_MIN_HISTORY_BARS,
    "REGIME_RS_LOOKBACK_BARS": REGIME_RS_LOOKBACK_BARS,
    "ENTRY_DONCHIAN_BARS": ENTRY_DONCHIAN_BARS,
    "EXIT_ATR_BARS": EXIT_ATR_BARS,
    "EXIT_STOP_ATR_MULT": EXIT_STOP_ATR_MULT,
    "EXIT_TRAIL_ATR_MULT": EXIT_TRAIL_ATR_MULT,
    "EXIT_TRAIL_LOOKBACK_BARS": EXIT_TRAIL_LOOKBACK_BARS,
}

# --------------------------------------------------------------------------
# 验证计划（文档 6.3 / 6.4）—— 预注册，看到回测结果之前定稿
# --------------------------------------------------------------------------

# 刻意小：4 个参数各 2 个取值 ⇒ 16 组。每一格都是文档 6.3 表格里写死的那几个值。
# （文档 6.3 的标题写「32 组」，但表格里只有这四个二维参数，乘积是 16；本模块以
# 表格枚举的取值为准 —— 16 比 32 更小，方向是保守的。改动已回写进文档 6.3。）
PARAM_GRID = {
    "REGIME_MA_LONG_BARS": (150, 210),
    "ENTRY_DONCHIAN_BARS": (20, 55),
    "EXIT_STOP_ATR_MULT": (2.0, 3.0),
    "EXIT_TRAIL_ATR_MULT": (3.0, 4.0),
}

OOS_FOLDS = 5
OOS_MIN_POSITIVE_FOLDS = 4
OOS_MIN_PROFIT_FACTOR = 1.15
OOS_MIN_SAME_CELL_FOLDS = 4
CONTROL_PERMUTATIONS = 200
CONTROL_ALPHA = 0.05

# 验证单元是组合，不是单币（文档 6.1）：单币日线上只有 30~60 次突破，
# 做不了统计推断。币池是「今天市值前列」的静态近似，幸存者偏差记在 8.5.3。
DEFAULT_SYMBOLS = (
    "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "ADAUSDT",
    "DOGEUSDT", "TRXUSDT", "AVAXUSDT", "LINKUSDT", "DOTUSDT", "LTCUSDT",
    "SHIBUSDT", "BCHUSDT", "NEARUSDT", "UNIUSDT", "ATOMUSDT", "ETCUSDT",
    "FILUSDT", "ICPUSDT", "AAVEUSDT", "ALGOUSDT", "XLMUSDT", "VETUSDT",
)

# 归档从 2017-08 开始（BTCUSDT 2017-08-17 上市）。
ARCHIVE_START = "2017-08"


def resolve_params(overrides: dict | None = None) -> dict:
    """默认参数 + 覆盖项。返回值一定是完整的参数快照，不共享可变状态。"""
    params = dict(DEFAULT_PARAMS)
    params.update(overrides or {})
    return params


def grid() -> list:
    """文档 6.3 的 16 组参数组合，顺序固定（便于比较与复现）。"""
    import itertools

    keys = tuple(PARAM_GRID)
    return [
        dict(zip(keys, values))
        for values in itertools.product(*(PARAM_GRID[key] for key in keys))
    ]
