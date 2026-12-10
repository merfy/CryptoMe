"""Single-process FastAPI workbench application."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from apps.api.routers.auth import build_auth_router, resolve_current_user
from apps.api.routers.insights import build_insights_router
from apps.api.routers.overview import build_overview_router
from apps.api.routers.system import build_system_router
from apps.api.routers.trading import build_trading_router
from apps.api.routers.watchlist import build_watchlist_router
from apps.api.security import (
    ComputeGuard,
    SlidingWindowRateLimiter,
    client_ip_from_request,
    enforce_admin_in_public_mode,
)
from crypto_core.auth_store import AuthStore
from crypto_core.coin_hub import CoinQuantHubService
from crypto_core.execution import PaperBroker, RiskConfig, RiskGuardrails
from crypto_core.execution.paper_broker import DEFAULT_USER_ID
from crypto_core.market_overview import MarketOverviewService
from crypto_core.oauth_providers import AuthConfig
from crypto_core.paths import TRADING_DATA_DIR, WEB_DIST_DIR
from crypto_core.registry import ProjectRegistry, discover_projects
from crypto_core.runtime_config import RuntimeConfig
from crypto_core.scheduler import BackgroundScheduler, TopicEventBus

_ADMIN_POST_PATHS = frozenset(
    {
        "/api/projects/momentum-scanner/scan",
        "/api/projects/funding-carry/sync",
    }
)


def _default_broker_factory() -> PaperBroker:
    return PaperBroker(
        TRADING_DATA_DIR / "paper_trading.db",
        guardrails=RiskGuardrails(RiskConfig.from_env(TRADING_DATA_DIR / "STOP")),
    )


def _register_background_jobs(
    scheduler: BackgroundScheduler,
    cfg: RuntimeConfig,
    overview_service: MarketOverviewService,
    hub_service: CoinQuantHubService,
    auth_store: AuthStore,
) -> None:
    def job_overview() -> dict[str, Any]:
        data = overview_service.get_overview(live=True, refresh=True)
        regime = data.get("regime") or {}
        return {
            "regime": regime.get("label"),
            "degraded_count": len(data.get("degraded_sources") or []),
        }

    def job_news() -> dict[str, Any]:
        news = overview_service.get_news(live=True, refresh=True, limit=60)
        return {"total": news.get("total", 0), "sources_ok": news.get("sources_ok", 0)}

    def job_funding_sync() -> dict[str, Any]:
        from projects.funding_carry.client import FundingClient
        from projects.funding_carry.service import compute_opportunities

        counts = FundingClient().sync_all()
        compute_opportunities(allow_live_premium=True)
        return {"symbols": len(counts), "records": sum(counts.values())}

    def job_scanner() -> dict[str, Any]:
        from projects.momentum_scanner.project import run_scheduled_scan

        state = run_scheduled_scan()
        return {
            "last_error": state.get("last_error"),
            "last_summary": state.get("last_summary"),
        }

    def job_catalog_sync() -> dict[str, Any]:
        items = hub_service.catalog.sync(allow_network=True)
        return {"symbols": len(items)}

    def job_watchlist_ingest() -> dict[str, Any]:
        watched = auth_store.list_all_watched_symbols()
        return hub_service.ingestion.process_batch(extra_symbols=watched, max_symbols=5)

    def job_quote_warm() -> dict[str, Any]:
        from projects.funding_carry.service import warm_premium_cache

        res = hub_service.warm_market_quotes()
        try:
            res["carry_premiums"] = warm_premium_cache()
        except Exception:
            res["carry_premiums"] = 0
        return res

    scheduler.register(
        "quote_warm",
        "quotes",
        60,
        job_quote_warm,
        initial_delay_sec=0.5,
    )

    scheduler.register(
        "overview_refresh",
        "overview",
        cfg.overview_interval_sec,
        job_overview,
        initial_delay_sec=1.0,
    )
    scheduler.register(
        "news_refresh",
        "news",
        cfg.news_interval_sec,
        job_news,
        initial_delay_sec=6.0,
    )
    scheduler.register(
        "funding_sync",
        "funding_carry",
        cfg.funding_interval_sec,
        job_funding_sync,
        initial_delay_sec=25.0,
    )
    scheduler.register(
        "momentum_scan",
        "scanner",
        cfg.scanner_interval_sec,
        job_scanner,
        initial_delay_sec=60.0,
    )
    scheduler.register(
        "catalog_sync",
        "catalog",
        3600,
        job_catalog_sync,
        initial_delay_sec=3.0,
    )
    scheduler.register(
        "watchlist_ingest",
        "watchlist_data",
        120,
        job_watchlist_ingest,
        initial_delay_sec=15.0,
    )


def _make_broker_for_user(
    base_factory: Callable[[], PaperBroker],
) -> Callable[[str], PaperBroker]:
    def _for_user(user_id: str) -> PaperBroker:
        sample = base_factory()
        if user_id == DEFAULT_USER_ID:
            return sample
        return PaperBroker(
            sample.db_path,
            user_id=user_id,
            initial_equity_usd=sample.initial_equity_usd,
            fee_pct=sample.fee_pct,
            slippage_pct=sample.slippage_pct,
            guardrails=sample.guardrails,
        )

    return _for_user


def create_app(
    *,
    registry: ProjectRegistry | None = None,
    broker_factory: Callable[[], PaperBroker] | None = None,
    broker_for_user: Callable[[str], PaperBroker] | None = None,
    web_dist_dir: Path | None = None,
    runtime_config: RuntimeConfig | None = None,
    enable_scheduler: bool | None = None,
    overview_service: MarketOverviewService | None = None,
    auth_store: AuthStore | None = None,
    auth_config: AuthConfig | None = None,
    hub_service: CoinQuantHubService | None = None,
) -> FastAPI:
    cfg = runtime_config or RuntimeConfig.from_env()
    auth_cfg = auth_config or AuthConfig.from_env(public_mode=cfg.public_mode)
    store = auth_store or AuthStore()
    should_run_scheduler = cfg.enable_scheduler if enable_scheduler is None else enable_scheduler
    event_bus = TopicEventBus()
    overview_svc = overview_service or MarketOverviewService()
    hub_svc = hub_service or CoinQuantHubService()
    scheduler = BackgroundScheduler(event_bus)
    _register_background_jobs(scheduler, cfg, overview_svc, hub_svc, store)

    compute_guard = ComputeGuard(
        SlidingWindowRateLimiter(cfg.compute_rate_limit_per_min, window_sec=60.0),
        cfg.max_concurrent_compute,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if should_run_scheduler:
            scheduler.start()
        try:
            yield
        finally:
            scheduler.stop()

    app = FastAPI(
        title="CryptoMe Workbench",
        version="2.0.0",
        description="Personal quantitative research & paper/live trading workbench",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def public_guard_middleware(request: Request, call_next):
        if request.method == "POST":
            path = request.url.path.rstrip("/")
            if path in _ADMIN_POST_PATHS:
                user = resolve_current_user(request, store, auth_cfg)
                try:
                    enforce_admin_in_public_mode(request, cfg, user=user)
                except HTTPException as exc:
                    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
            elif cfg.public_mode and (path.endswith("/replay") or path.endswith("/backtest")):
                ip = client_ip_from_request(request)
                try:
                    with compute_guard.acquire(ip):
                        return await call_next(request)
                except HTTPException as exc:
                    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return await call_next(request)

    proj_registry = registry or discover_projects()
    broker = broker_factory or _default_broker_factory
    per_user_broker = broker_for_user or _make_broker_for_user(broker)
    app.include_router(
        build_system_router(
            proj_registry,
            config=cfg,
            event_bus=event_bus,
            scheduler=scheduler,
            auth_store=store,
            auth_config=auth_cfg,
        )
    )
    app.include_router(build_auth_router(store, auth_cfg, cfg))
    app.include_router(
        build_overview_router(
            broker,
            service=overview_svc,
            config=cfg,
            event_bus=event_bus,
            broker_for_user=per_user_broker,
            auth_store=store,
            auth_config=auth_cfg,
        )
    )
    app.include_router(
        build_trading_router(
            broker,
            broker_for_user=per_user_broker,
            auth_store=store,
            auth_config=auth_cfg,
            runtime_config=cfg,
        )
    )
    app.include_router(
        build_watchlist_router(
            store,
            auth_cfg,
            cfg,
            hub_svc,
            overview_svc,
            scheduler=scheduler,
        )
    )
    app.include_router(
        build_insights_router(
            store,
            auth_cfg,
            cfg,
            hub_svc,
            overview_svc,
        )
    )

    for project in proj_registry.list_projects():
        if project.router_factory is not None:
            app.include_router(project.router_factory(), prefix=project.route_prefix)

    dist = Path(web_dist_dir) if web_dist_dir else WEB_DIST_DIR
    if dist.is_dir():
        assets_dir = dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        index_file = dist / "index.html"

        @app.get("/", include_in_schema=False)
        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str = ""):
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(status_code=404, detail="API endpoint not found")
            candidate = (dist / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist.resolve()):
                return FileResponse(candidate)
            if index_file.is_file():
                return FileResponse(index_file)
            raise HTTPException(status_code=404, detail="Frontend bundle not built")

    return app


app = create_app()
