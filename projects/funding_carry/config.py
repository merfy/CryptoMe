"""Frozen pre-registered parameters for Funding Carry."""

from __future__ import annotations

from crypto_core.paths import DATA_DIR, MARKET_DATA_DIR

FUTURES_BASE_URL = "https://fapi.binance.com"
FUNDING_DATA_DIR = MARKET_DATA_DIR / "funding"
CARRY_DATA_DIR = DATA_DIR / "funding_carry"
VALIDATION_REPORT_PATH = CARRY_DATA_DIR / "validation.json"

DEFAULT_SYMBOLS: tuple[str, ...] = (
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "ADAUSDT",
    "DOGEUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "TRXUSDT",
    "DOTUSDT",
    "NEARUSDT",
    "UNIUSDT",
    "AAVEUSDT",
)

ARCHIVE_START_MS = 1_577_836_800_000  # 2020-01-01T00:00:00Z

ENTER_ANN_7D_PCT = 12.0
ENTER_ANN_3D_PCT = 8.0
EXIT_ANN_7D_PCT = 3.0
EXIT_ANN_3D_PCT = 0.0

MAX_POSITIONS = 5
SLOT_SPOT_FRACTION = 0.5  # 50% spot + 50% 1x perp short -> 0.5x notional per slot capital
ONE_WAY_LEG_COST_ON_NOTIONAL = 0.0025  # 0.25% one-way across spot+perp -> 0.50% RT on notional = 0.25% RT on slot capital

CROWDING_HIGH_ANN_PCT = 40.0
CROWDING_LOW_ANN_PCT = -20.0

VALIDATION_FOLDS = 5

GATE_MIN_CAGR_PCT = 5.0
GATE_MIN_SHARPE = 1.20
GATE_MAX_DRAWDOWN_PCT = 5.0
GATE_MIN_POSITIVE_FOLDS = 4
