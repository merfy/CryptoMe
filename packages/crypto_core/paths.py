"""Centralized filesystem paths for the CryptoMe monorepo."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def data_root() -> Path:
    override = os.environ.get("CRYPTOME_DATA_DIR")
    return Path(override).expanduser().resolve() if override else REPO_ROOT / "data"


DATA_DIR = data_root()
MARKET_DATA_DIR = DATA_DIR / "market"
SCANNER_DATA_DIR = DATA_DIR / "scanner"
TA_DATA_DIR = DATA_DIR / "ta"
TRADING_DATA_DIR = DATA_DIR / "trading"
LOGS_DIR = REPO_ROOT / "logs"
PROJECTS_DIR = REPO_ROOT / "projects"
WEB_DIST_DIR = REPO_ROOT / "apps" / "web" / "dist"
