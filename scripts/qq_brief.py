#!/usr/bin/env python3
"""Daily QQ briefing entrypoint using the unified CryptoMe monorepo."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT))

from projects.momentum_scanner.qq_brief import main

if __name__ == "__main__":
    raise SystemExit(main())
