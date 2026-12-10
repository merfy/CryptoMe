"""Binance USD-M Futures funding rate archive & live premium index client."""

from __future__ import annotations

import csv
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from crypto_core.http import Fetcher, get_json
from projects.funding_carry import config

CACHE_COLUMNS = ("funding_time_ms", "funding_rate", "mark_price")


@dataclass(frozen=True)
class FundingRecord:
    funding_time_ms: int
    funding_rate: float
    mark_price: float | None = None


def write_funding_cache(path: Path, records: Sequence[FundingRecord]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    merged = {r.funding_time_ms: r for r in records}
    ordered = [merged[k] for k in sorted(merged)]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CACHE_COLUMNS)
        for rec in ordered:
            writer.writerow(
                [
                    rec.funding_time_ms,
                    f"{rec.funding_rate:.10g}",
                    "" if rec.mark_price is None else f"{rec.mark_price:.10g}",
                ]
            )


def load_funding_cache(path: Path) -> list[FundingRecord]:
    path = Path(path)
    if not path.is_file():
        return []
    out: list[FundingRecord] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        for row in reader:
            if not row or not row[0].isdigit():
                continue
            try:
                mark = float(row[2]) if len(row) > 2 and row[2] != "" else None
                out.append(
                    FundingRecord(
                        funding_time_ms=int(row[0]),
                        funding_rate=float(row[1]),
                        mark_price=mark,
                    )
                )
            except (IndexError, ValueError):
                continue
    out.sort(key=lambda r: r.funding_time_ms)
    return out


class FundingClient:
    def __init__(
        self,
        base_url: str = config.FUTURES_BASE_URL,
        funding_dir: Path | None = None,
        proxy: str | None = None,
        fetch: Fetcher | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.funding_dir = Path(funding_dir) if funding_dir else config.FUNDING_DATA_DIR
        self.proxy = (
            proxy
            if proxy is not None
            else (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or None)
        )
        self._injected = fetch
        self.timeout = timeout

    def _get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        url = self.base_url + path
        if self._injected is not None:
            return self._injected(url, params or {}, self.timeout, self.proxy)
        return get_json(url, params, timeout=self.timeout, proxy=self.proxy)

    def cache_path(self, symbol: str) -> Path:
        return self.funding_dir / f"{symbol.strip().upper()}.csv"

    def load(self, symbol: str) -> list[FundingRecord]:
        return load_funding_cache(self.cache_path(symbol))

    def list_cached_symbols(self) -> list[str]:
        if not self.funding_dir.is_dir():
            return []
        return sorted(p.stem for p in self.funding_dir.glob("*.csv") if p.is_file())

    def fetch_history(
        self,
        symbol: str,
        *,
        start_ms: int = config.ARCHIVE_START_MS,
        end_ms: int | None = None,
    ) -> list[FundingRecord]:
        sym = symbol.strip().upper()
        cursor = start_ms
        end = end_ms if end_ms is not None else int(time.time() * 1000)
        collected: list[FundingRecord] = []

        while cursor <= end:
            rows = self._get(
                "/fapi/v1/fundingRate",
                {"symbol": sym, "startTime": cursor, "endTime": end, "limit": 1000},
            )
            if not rows:
                break
            batch: list[FundingRecord] = []
            for row in rows:
                try:
                    t_ms = int(row["fundingTime"])
                    rate = float(row["fundingRate"])
                    mark_raw = row.get("markPrice")
                    mark = float(mark_raw) if mark_raw not in (None, "") else None
                    batch.append(FundingRecord(t_ms, rate, mark))
                except (KeyError, TypeError, ValueError):
                    continue
            if not batch:
                break
            collected.extend(batch)
            last_t = max(r.funding_time_ms for r in batch)
            if len(rows) < 1000 or last_t < cursor:
                break
            cursor = last_t + 1
        return collected

    def sync_symbol(self, symbol: str, *, verbose: bool = False) -> list[FundingRecord]:
        sym = symbol.strip().upper()
        existing = self.load(sym)
        start_ms = existing[-1].funding_time_ms + 1 if existing else config.ARCHIVE_START_MS
        new_records = self.fetch_history(sym, start_ms=start_ms)
        merged = existing + new_records
        if merged:
            write_funding_cache(self.cache_path(sym), merged)
        if verbose:
            print(f"  {sym:<12} total={len(merged)} (+{len(new_records)})")
        return self.load(sym)

    def sync_all(
        self,
        symbols: Sequence[str] = config.DEFAULT_SYMBOLS,
        *,
        workers: int = 4,
        verbose: bool = False,
    ) -> dict[str, int]:
        results: dict[str, int] = {}
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = {pool.submit(self.sync_symbol, sym, verbose=verbose): sym for sym in symbols}
            for fut, sym in futs.items():
                try:
                    recs = fut.result()
                    results[sym] = len(recs)
                except Exception:
                    results[sym] = len(self.load(sym))
        return results

    def premium_index(self) -> dict[str, dict[str, Any]]:
        rows = self._get("/fapi/v1/premiumIndex")
        out: dict[str, dict[str, Any]] = {}
        if not isinstance(rows, list):
            return out
        for row in rows:
            sym = row.get("symbol")
            if not sym:
                continue
            try:
                mark = float(row.get("markPrice") or 0.0)
                idx = float(row.get("indexPrice") or 0.0)
                basis_bps = ((mark / idx - 1.0) * 10_000.0) if idx > 0 else None
                out[sym] = {
                    "mark_price": mark,
                    "index_price": idx,
                    "basis_bps": round(basis_bps, 2) if basis_bps is not None else None,
                    "last_funding_rate": float(row.get("lastFundingRate") or 0.0),
                    "next_funding_time_ms": int(row.get("nextFundingTime") or 0),
                }
            except (TypeError, ValueError):
                continue
        return out
