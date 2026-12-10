"""Momentum Scanner subproject registration and FastAPI router."""

from __future__ import annotations

import threading
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from crypto_core.paths import SCANNER_DATA_DIR
from crypto_core.registry import ResearchProject, StrategyMeta
from projects.momentum_scanner.clients.binance import BinanceClient
from projects.momentum_scanner.clients.binance_futures import BinanceFuturesClient
from projects.momentum_scanner.clients.coingecko import CoinGeckoClient
from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services import plan_service, view_model
from projects.momentum_scanner.services.scan_service import ScanResult, ScanService
from projects.momentum_scanner.store import history_index, snapshot


class ScanTriggerRequest(BaseModel):
    symbols: list[str] | None = None
    rvol_basis: Literal["day", "hour"] = "day"
    no_futures: bool = False
    no_coingecko: bool = False


_SCAN_LOCK = threading.Lock()
_SCAN_STATE: dict[str, Any] = {
    "running": False,
    "started_at": None,
    "finished_at": None,
    "last_error": None,
    "last_summary": None,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _serialize_plan(plan: plan_service.EntryPlan | None) -> dict[str, Any] | None:
    if plan is None:
        return None
    return asdict(plan)


def _serialize_scan(
    result: ScanResult,
    *,
    source_file: str | None = None,
    target_stamp: str | None = None,
    include_diff: bool = True,
) -> dict[str, Any]:
    payload = snapshot.result_to_dict(result)
    deltas: dict[str, dict[str, Any]] = {}
    if include_diff:
        entries = history_index.load_or_sync_history_index(SCANNER_DATA_DIR)
        run_diff, deltas, recently_removed = history_index.build_scan_diff(
            entries, target_stamp=target_stamp, current_result=result
        )
        payload["diff"] = run_diff
        payload["recently_removed"] = recently_removed
    for row, candidate in zip(payload["candidates"], result.candidates):
        row["blocking_veto_codes"] = candidate.blocking_veto_codes
        row["advisory_veto_codes"] = candidate.advisory_veto_codes
        row["passed_all_veto"] = candidate.passed_all_veto
        row["entry_plan"] = _serialize_plan(plan_service.plan_entry(candidate.symbol, candidate.price))
        if candidate.symbol in deltas:
            row["delta"] = deltas[candidate.symbol]
    payload["summary_line"] = view_model.scan_summary_line(result)
    payload["health_warning"] = view_model.scan_health_warning(result)
    payload["no_data"] = result.no_data
    payload["source_file"] = source_file
    return payload


def _run_scan_job(req: ScanTriggerRequest) -> None:
    try:
        cfg = settings.Settings(
            rvol_basis=req.rvol_basis,
            use_coingecko=not req.no_coingecko,
        )
        binance = BinanceClient(proxy=cfg.proxy)
        coingecko = (
            CoinGeckoClient(api_key=cfg.coingecko_api_key, proxy=cfg.proxy)
            if cfg.use_coingecko
            else None
        )
        futures = None if req.no_futures else BinanceFuturesClient(proxy=cfg.proxy)
        service = ScanService(binance, coingecko, futures=futures, cfg=cfg)
        symbols = [s.strip().upper() for s in req.symbols if s.strip()] if req.symbols else None
        result = service.run(symbols=symbols)
        if result.no_data:
            with _SCAN_LOCK:
                _SCAN_STATE["last_error"] = (
                    f"扫描未取到行情数据（{len(result.errors)} 个请求失败），已保留旧快照。"
                )
        else:
            snapshot.write_snapshot(result, data_dir=SCANNER_DATA_DIR, write_latest=True)
            with _SCAN_LOCK:
                _SCAN_STATE["last_error"] = None
                _SCAN_STATE["last_summary"] = {
                    "scanned": result.scanned_symbols,
                    "strong": result.strong_count,
                    "watch": result.watch_count,
                    "full_computed": result.full_computed,
                }
    except Exception as exc:  # noqa: BLE001
        with _SCAN_LOCK:
            _SCAN_STATE["last_error"] = str(exc)
    finally:
        with _SCAN_LOCK:
            _SCAN_STATE["running"] = False
            _SCAN_STATE["finished_at"] = _now_iso()


def run_scheduled_scan(req: ScanTriggerRequest | None = None) -> dict[str, Any]:
    """Run one synchronous scan safely under _SCAN_LOCK for background scheduler."""
    payload = req or ScanTriggerRequest()
    with _SCAN_LOCK:
        if _SCAN_STATE["running"]:
            return {"started": False, **_SCAN_STATE}
        _SCAN_STATE["running"] = True
        _SCAN_STATE["started_at"] = _now_iso()
        _SCAN_STATE["finished_at"] = None
        _SCAN_STATE["last_error"] = None
    _run_scan_job(payload)
    with _SCAN_LOCK:
        return dict(_SCAN_STATE)


def build_router() -> APIRouter:
    router = APIRouter(tags=["momentum-scanner"])

    @router.get("/latest")
    def get_latest() -> dict[str, Any]:
        path = snapshot.latest_snapshot(SCANNER_DATA_DIR)
        if path is None:
            return {
                "empty": True,
                "candidates": [],
                "counts": {
                    "scanned": 0,
                    "full_computed": 0,
                    "prescreened_skipped": 0,
                    "strong": 0,
                    "watch": 0,
                    "data_issue": 0,
                    "excluded_tokenized": 0,
                },
                "summary_line": "尚无扫描快照",
                "health_warning": None,
                "no_data": False,
            }
        result = snapshot.read_snapshot(path)
        payload = _serialize_scan(result, source_file=path.name)
        payload["empty"] = False
        return payload

    @router.get("/history")
    def get_history(limit: int = Query(default=96, ge=1, le=365)) -> dict[str, Any]:
        entries = history_index.load_or_sync_history_index(SCANNER_DATA_DIR)
        items = history_index.annotate_history_diffs(entries)
        return {"items": items[:limit], "total": len(items)}

    @router.get("/history/{stamp}")
    def get_history_detail(stamp: str) -> dict[str, Any]:
        if not snapshot.SNAPSHOT_NAME_RE.match(stamp):
            raise HTTPException(status_code=400, detail="Invalid snapshot stamp")
        path = SCANNER_DATA_DIR / "history" / f"{stamp}.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Snapshot not found")
        result = snapshot.read_snapshot(path)
        payload = _serialize_scan(result, source_file=path.name, target_stamp=stamp)
        payload["empty"] = False
        return payload

    @router.post("/scan")
    def trigger_scan(req: ScanTriggerRequest | None = None) -> dict[str, Any]:
        payload = req or ScanTriggerRequest()
        with _SCAN_LOCK:
            if _SCAN_STATE["running"]:
                return {"started": False, **_SCAN_STATE}
            _SCAN_STATE["running"] = True
            _SCAN_STATE["started_at"] = _now_iso()
            _SCAN_STATE["finished_at"] = None
            _SCAN_STATE["last_error"] = None
        thread = threading.Thread(target=_run_scan_job, args=(payload,), daemon=True)
        thread.start()
        return {"started": True, **_SCAN_STATE}

    @router.get("/scan/status")
    def scan_status() -> dict[str, Any]:
        with _SCAN_LOCK:
            return dict(_SCAN_STATE)

    @router.get("/plan/{symbol}")
    def compute_plan(
        symbol: str,
        price: float | None = Query(default=None, gt=0),
        equity_usd: float = Query(default=settings.PLAN_EQUITY_USD, gt=0),
        risk_pct: float = Query(default=settings.PLAN_RISK_PER_TRADE_PCT, gt=0, le=10),
        stop_pct: float = Query(default=settings.PLAN_STOP_LOSS_PCT, gt=0, le=50),
        max_position_pct: float = Query(default=settings.PLAN_MAX_POSITION_PCT, gt=0, le=100),
        open_positions: int = Query(default=0, ge=0, le=20),
    ) -> dict[str, Any]:
        sym = symbol.strip().upper()
        base_price = price
        if base_price is None:
            latest = snapshot.latest_snapshot(SCANNER_DATA_DIR)
            if latest is not None:
                res = snapshot.read_snapshot(latest)
                match = next((c for c in res.candidates if c.symbol == sym), None)
                if match:
                    base_price = match.price
        plan = plan_service.plan_entry(
            sym,
            base_price,
            equity_usd=equity_usd,
            risk_pct=risk_pct,
            stop_pct=stop_pct,
            max_position_pct=max_position_pct,
            open_positions=open_positions,
        )
        if plan is None:
            raise HTTPException(status_code=404, detail=f"No price available for {sym}")
        return _serialize_plan(plan) or {}

    return router


PROJECT = ResearchProject(
    id="momentum-scanner",
    title="强势币动量扫描",
    subtitle="Crypto Momentum Scanner",
    category="市场扫描",
    description="基于 Ross Crypto 6 条筛选全市场放量强势币，叠加 8 条三态否决与风险预算分批入场计划。",
    status="paper_ready",
    route_prefix="/api/projects/momentum-scanner",
    ui_path="/scanner",
    order=10,
    strategies=(
        StrategyMeta(
            id="ross_crypto_6",
            name="Ross Crypto 6 动量扫描",
            version="v1.0",
            status="paper_ready",
            summary="24h 涨幅 + RVOL50 + 流通市值 + 成交额 + 相对 BTC 强度 + 8 条三态一票否决",
            validation_passed=None,
        ),
    ),
    router_factory=build_router,
)
