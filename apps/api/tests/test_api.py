from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.main import create_app
from crypto_core.auth_store import AuthStore
from crypto_core.coin_hub import CoinQuantHubService, OnDemandIngestionQueue, SymbolCatalog
from crypto_core.execution import PaperBroker, RiskConfig, RiskGuardrails
from crypto_core.market_overview import MarketOverviewService
from crypto_core.oauth_providers import AuthConfig
from crypto_core.runtime_config import RuntimeConfig


def _isolated_app(
    tmp_path: Path,
    *,
    runtime_config: RuntimeConfig | None = None,
):
    db_path = tmp_path / "paper.db"
    stop_path = tmp_path / "STOP"
    auth_db = tmp_path / "users.db"

    def factory() -> PaperBroker:
        return PaperBroker(
            db_path,
            initial_equity_usd=10_000.0,
            guardrails=RiskGuardrails(RiskConfig(stop_file_path=stop_path)),
        )

    cfg = runtime_config or RuntimeConfig(enable_scheduler=False)
    empty_market = tmp_path / "empty_market"
    empty_scanner = tmp_path / "empty_scanner"
    offline_overview = MarketOverviewService(
        market_data_dir=empty_market,
        scanner_data_dir=empty_scanner,
        json_fetcher=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline test")),
        text_fetcher=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline test")),
    )
    offline_hub = CoinQuantHubService(
        market_data_dir=empty_market,
        scanner_data_dir=empty_scanner,
        catalog=SymbolCatalog(market_data_dir=empty_market),
        ingestion=OnDemandIngestionQueue(market_data_dir=empty_market),
        json_fetcher=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline test")),
    )
    return create_app(
        broker_factory=factory,
        runtime_config=cfg,
        enable_scheduler=False,
        overview_service=offline_overview,
        auth_store=AuthStore(auth_db),
        auth_config=AuthConfig.from_env(public_mode=cfg.public_mode),
        hub_service=offline_hub,
    )


def _isolated_client(
    tmp_path: Path,
    *,
    runtime_config: RuntimeConfig | None = None,
) -> TestClient:
    return TestClient(_isolated_app(tmp_path, runtime_config=runtime_config))


def test_health_and_project_discovery(tmp_path: Path) -> None:
    client = _isolated_client(tmp_path)
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.json()["projects_count"] >= 2

    projects = client.get("/api/projects").json()["projects"]
    ids = [p["id"] for p in projects]
    assert "momentum-scanner" in ids
    assert "single-coin-ta" in ids
    assert "tsmom-ensemble" in ids
    assert "xs-momentum" in ids
    assert "funding-carry" in ids

    by_id = {p["id"]: p for p in projects}
    assert by_id["momentum-scanner"]["ui_mode"] == "standalone"
    assert by_id["funding-carry"]["ui_mode"] == "standalone"
    assert by_id["single-coin-ta"]["ui_mode"] == "strategy_lab"
    assert by_id["single-coin-ta"]["lab_kind"] == "single_coin"
    assert by_id["tsmom-ensemble"]["ui_mode"] == "strategy_lab"
    assert by_id["tsmom-ensemble"]["lab_kind"] == "portfolio"
    assert by_id["xs-momentum"]["ui_mode"] == "strategy_lab"
    assert by_id["xs-momentum"]["lab_kind"] == "portfolio"


def test_new_strategy_projects_endpoints(tmp_path: Path) -> None:
    client = _isolated_client(tmp_path)

    tsmom_sig = client.get("/api/projects/tsmom-ensemble/signals")
    assert tsmom_sig.status_code == 200
    assert len(tsmom_sig.json()["positions"]) >= 1

    tsmom_val = client.get("/api/projects/tsmom-ensemble/validation")
    assert tsmom_val.status_code == 200
    assert len(tsmom_val.json()["gates"]) == 5

    xs_rank = client.get("/api/projects/xs-momentum/rankings")
    assert xs_rank.status_code == 200
    assert len(xs_rank.json()["rankings"]) >= 1

    xs_val = client.get("/api/projects/xs-momentum/validation")
    assert xs_val.status_code == 200
    assert len(xs_val.json()["gates"]) == 5

    fc_opp = client.get("/api/projects/funding-carry/opportunities?live=false")
    assert fc_opp.status_code == 200
    assert fc_opp.json()["symbols_count"] >= 1

    fc_val = client.get("/api/projects/funding-carry/validation")
    assert fc_val.status_code == 200
    assert fc_val.json()["passed"] is True


def test_scanner_endpoints_with_real_migrated_data(tmp_path: Path) -> None:
    client = _isolated_client(tmp_path)
    latest = client.get("/api/projects/momentum-scanner/latest")
    assert latest.status_code == 200
    body = latest.json()
    assert not body["empty"]
    assert len(body["candidates"]) >= 1

    first_symbol = body["candidates"][0]["symbol"]
    plan = client.get(f"/api/projects/momentum-scanner/plan/{first_symbol}")
    assert plan.status_code == 200
    assert len(plan.json()["tranches"]) == 3

    history = client.get("/api/projects/momentum-scanner/history?limit=10")
    assert history.status_code == 200
    assert history.json()["total"] >= 1
    hist_items = history.json()["items"]
    hist_keys = [
        str(item["end_utc"] or item["scan_started_utc"] or item["stamp"])
        for item in hist_items
    ]
    assert hist_keys == sorted(hist_keys, reverse=True)


def test_single_coin_ta_and_klines_endpoints(tmp_path: Path) -> None:
    client = _isolated_client(tmp_path)

    strategies = client.get("/api/projects/single-coin-ta/strategies")
    assert strategies.status_code == 200
    strat_ids = [item["id"] for item in strategies.json()["items"]]
    assert strat_ids == ["donchian_v01", "price_action_v02"]

    klines = client.get("/api/market/klines/BTCUSDT?limit=60")
    assert klines.status_code == 200
    assert klines.json()["source"] == "cache"
    assert len(klines.json()["candles"]) == 60

    analysis = client.get("/api/projects/single-coin-ta/analyze/BTCUSDT?strategy=donchian_v01&limit=120")
    assert analysis.status_code == 200
    payload = analysis.json()
    assert payload["symbol"] == "BTCUSDT"
    assert payload["strategy"]["validation_passed"] is False
    assert len(payload["overlays"]["lines"]) == 3

    missing = client.get("/api/projects/single-coin-ta/analyze/UNKNOWNCOIN999USDT?live=false")
    assert missing.status_code == 404

    replay = client.post(
        "/api/projects/single-coin-ta/replay",
        json={"strategy": "donchian_v01", "symbols": ["BTCUSDT", "ETHUSDT"], "start_date": "2023-01-01"},
    )
    assert replay.status_code == 200
    assert "summary" in replay.json()
    assert "trades" in replay.json()


def test_paper_trading_lifecycle_and_stop_switch(tmp_path: Path) -> None:
    client = _isolated_client(tmp_path)

    summary = client.get("/api/trading/paper/summary").json()
    assert summary["equity_usd"] == 10_000.0
    assert summary["stopped"] is False

    # Place order within 10% guardrail ($1000 max)
    order = client.post(
        "/api/trading/paper/orders",
        json={
            "symbol": "BTCUSDT",
            "notional_usd": 800.0,
            "price": 50_000.0,
            "stop_price": 47_500.0,
            "source_project": "momentum-scanner",
            "strategy_id": "ross_crypto_6",
        },
    ).json()
    assert order["accepted"] is True
    pos_id = order["position"]["id"]

    # Mark to market up
    mtm = client.post(
        "/api/trading/paper/mark-to-market",
        json={"prices": {"BTCUSDT": 52_000.0}, "allow_network": False},
    ).json()
    assert mtm["summary"]["unrealized_pnl_usd"] > 0

    # Close position
    closed = client.post(
        f"/api/trading/paper/positions/{pos_id}/close",
        json={"exit_price": 52_000.0},
    ).json()
    assert closed["trade"]["realized_pnl_usd"] > 0
    assert closed["summary"]["open_positions_count"] == 0

    # STOP switch blocks subsequent orders
    client.post("/api/trading/paper/stop", json={"stopped": True})
    blocked = client.post(
        "/api/trading/paper/orders",
        json={"symbol": "ETHUSDT", "notional_usd": 500.0, "price": 3000.0},
    ).json()
    assert blocked["accepted"] is False


def test_overview_endpoints_offline(tmp_path: Path) -> None:
    client = _isolated_client(tmp_path)

    overview = client.get("/api/overview?live=false")
    assert overview.status_code == 200
    payload = overview.json()
    for key in ("regime", "macro", "mini_charts", "core_coins", "derivatives", "news", "workbench"):
        assert key in payload
    assert len(payload["core_coins"]) == 5
    assert payload["workbench"]["paper"]["equity_usd"] == 10_000.0

    news = client.get("/api/overview/news?live=false&lang=zh&important_only=true")
    assert news.status_code == 200
    assert "items" in news.json()


def test_system_config_sse_and_public_mode_guards(tmp_path: Path) -> None:
    local_client = _isolated_client(tmp_path)
    cfg_resp = local_client.get("/api/system/config")
    assert cfg_resp.status_code == 200
    cfg_data = cfg_resp.json()
    assert cfg_data["public_mode"] is False
    assert cfg_data["capabilities"]["can_trigger_scan"] is True
    assert len(cfg_data["jobs"]) == 7

    sse_resp = local_client.get("/api/stream/events?once=true")
    assert sse_resp.status_code == 200
    assert sse_resp.headers["content-type"].startswith("text/event-stream")
    assert "event: init" in sse_resp.text

    pub_client = _isolated_client(
        tmp_path,
        runtime_config=RuntimeConfig(
            public_mode=True,
            admin_token="secret-xyz",
            enable_scheduler=False,
            compute_rate_limit_per_min=2,
        ),
    )
    pub_cfg = pub_client.get("/api/system/config").json()
    assert pub_cfg["public_mode"] is True
    assert pub_cfg["capabilities"] == {
        "can_trigger_scan": False,
        "can_sync_funding": False,
        "can_force_refresh": False,
    }

    # Admin capabilities unlock only with matching X-Admin-Token
    admin_cfg = pub_client.get(
        "/api/system/config", headers={"X-Admin-Token": "secret-xyz"}
    ).json()
    assert admin_cfg["capabilities"]["can_trigger_scan"] is True

    # Public mode blocks manual scan & funding sync without token
    scan_blocked = pub_client.post("/api/projects/momentum-scanner/scan")
    assert scan_blocked.status_code == 403
    sync_blocked = pub_client.post("/api/projects/funding-carry/sync")
    assert sync_blocked.status_code == 403

    # Public mode gracefully clamps refresh=true on overview without error
    ov = pub_client.get("/api/overview?live=false&refresh=true")
    assert ov.status_code == 200

    # Rate limit on heavy compute endpoint in public mode (2 rpm -> 3rd fails with 429)
    for _ in range(2):
        ok_rep = pub_client.post(
            "/api/projects/single-coin-ta/replay",
            json={"strategy": "donchian_v01", "symbols": ["BTCUSDT"], "start_date": "2024-01-01"},
        )
        assert ok_rep.status_code == 200
    limited = pub_client.post(
        "/api/projects/single-coin-ta/replay",
        json={"strategy": "donchian_v01", "symbols": ["BTCUSDT"], "start_date": "2024-01-01"},
    )
    assert limited.status_code == 429


def test_auth_flows_and_per_user_paper_isolation(tmp_path: Path) -> None:
    local_app = _isolated_app(tmp_path, runtime_config=RuntimeConfig(public_mode=False, enable_scheduler=False))
    c1 = TestClient(local_app)
    c2 = TestClient(local_app)

    prov = c1.get("/api/auth/providers").json()
    ids = {p["id"]: p for p in prov["providers"]}
    assert ids["email_otp"]["enabled"] is True
    assert ids["dev_login"]["enabled"] is True

    # Dev login as User A on c1
    login_a = c1.post("/api/auth/dev-login", json={"display_name": "TraderA", "email": "a@example.com"})
    assert login_a.status_code == 200
    assert c1.get("/api/auth/me").json()["authenticated"] is True

    # User A opens BTCUSDT paper position
    ord_a = c1.post(
        "/api/trading/paper/orders",
        json={"symbol": "BTCUSDT", "notional_usd": 600.0, "price": 50_000.0},
    ).json()
    assert ord_a["accepted"] is True
    assert c1.get("/api/trading/paper/summary").json()["open_positions_count"] == 1

    # Email OTP login as User B on c2 -> isolated $10,000 paper account
    otp_req = c2.post("/api/auth/email/request-code", json={"email": "b@example.com"})
    assert otp_req.status_code == 200
    preview = otp_req.json()["dev_preview_code"]
    otp_ver = c2.post("/api/auth/email/verify-code", json={"email": "b@example.com", "code": preview})
    assert otp_ver.status_code == 200
    assert c2.get("/api/auth/me").json()["user"]["email"] == "b@example.com"
    assert c2.get("/api/trading/paper/summary").json()["open_positions_count"] == 0

    # Logout clears session
    c2.post("/api/auth/logout")
    assert c2.get("/api/auth/me").json()["authenticated"] is False

    # Public mode blocks dev-login (403) and anonymous paper trading (401)
    pub_client = _isolated_client(
        tmp_path / "pub",
        runtime_config=RuntimeConfig(public_mode=True, enable_scheduler=False),
    )
    assert pub_client.post("/api/auth/dev-login", json={"display_name": "X", "email": "x@example.com"}).status_code == 403
    assert pub_client.get("/api/trading/paper/summary").status_code == 401
    assert (
        pub_client.post(
            "/api/trading/paper/orders",
            json={"symbol": "BTCUSDT", "notional_usd": 500.0, "price": 50_000.0},
        ).status_code
        == 401
    )


def test_watchlist_symbol_search_and_coin_hub_endpoints(tmp_path: Path) -> None:
    local_client = _isolated_client(tmp_path)

    search = local_client.get("/api/symbols/search?q=btc")
    assert search.status_code == 200
    assert "items" in search.json()

    # Local mode watchlist CRUD
    add_res = local_client.post("/api/watchlist", json={"symbol": "SOLUSDT"})
    assert add_res.status_code == 200
    assert add_res.json()["item"]["symbol"] == "SOLUSDT"

    wl = local_client.get("/api/watchlist?live=false").json()
    assert wl["is_default_preview"] is False
    assert [it["symbol"] for it in wl["items"]] == ["SOLUSDT"]

    hub = local_client.get("/api/coins/SOLUSDT/hub?live=false")
    assert hub.status_code == 200
    hub_data = hub.json()
    assert hub_data["meta"]["symbol"] == "SOLUSDT"
    assert hub_data["meta"]["watched"] is True

    deriv = local_client.get("/api/coins/SOLUSDT/derivatives?live=false")
    assert deriv.status_code == 200
    assert "has_perp" in deriv.json()

    del_res = local_client.delete("/api/watchlist/SOLUSDT")
    assert del_res.status_code == 200 and del_res.json()["removed"] is True

    # Public mode: anonymous GET returns preview, POST/DELETE return 401
    pub_app = _isolated_app(
        tmp_path / "pub_wl",
        runtime_config=RuntimeConfig(public_mode=True, enable_scheduler=False),
    )
    anon = TestClient(pub_app)
    preview = anon.get("/api/watchlist?live=false").json()
    assert preview["is_default_preview"] is True
    assert len(preview["items"]) == 5
    guest_wl = anon.get("/api/watchlist?live=false&symbols=BTCUSDT,SOLUSDT").json()
    assert guest_wl["is_guest_local"] is True
    assert [it["symbol"] for it in guest_wl["items"]] == ["BTCUSDT", "SOLUSDT"]
    assert anon.post("/api/watchlist", json={"symbol": "BTCUSDT"}).status_code == 401
    assert anon.delete("/api/watchlist/BTCUSDT").status_code == 401


def test_insights_and_alerts_endpoints(tmp_path: Path) -> None:
    local_client = _isolated_client(tmp_path)

    tr = local_client.get("/api/insights/track-record?limit=10")
    assert tr.status_code == 200
    assert "horizons" in tr.json()

    chk = local_client.get("/api/insights/portfolio-checkup?symbols=BTCUSDT,ETHUSDT&days=60")
    assert chk.status_code == 200
    assert "available" in chk.json()

    sub_get = local_client.get("/api/alerts/subscription")
    assert sub_get.status_code == 200
    assert "preview_text" in sub_get.json()

    sub_put = local_client.put(
        "/api/alerts/subscription",
        json={
            "enabled": True,
            "channel": "webhook",
            "webhook_url": "https://example.com/hook",
            "daily_brief": True,
        },
    )
    assert sub_put.status_code == 200
    assert sub_put.json()["subscription"]["enabled"] is True

    # Public mode allows guest GET on alerts/insights, blocks PUT without login
    pub_client = _isolated_client(
        tmp_path / "pub_insights",
        runtime_config=RuntimeConfig(public_mode=True, enable_scheduler=False),
    )
    assert pub_client.get("/api/alerts/subscription").status_code == 200
    assert (
        pub_client.put(
            "/api/alerts/subscription",
            json={"enabled": True, "channel": "webhook", "webhook_url": "https://example.com/hook"},
        ).status_code
        == 401
    )


def test_email_otp_multilingual_messages_and_smtp(tmp_path: Path, monkeypatch) -> None:
    from unittest.mock import MagicMock
    from packages.crypto_core.oauth_providers import AuthConfig, send_email_otp

    local_client = _isolated_client(tmp_path)

    res_en = local_client.post(
        "/api/auth/email/request-code",
        json={"email": "en-user@example.com", "lang": "en"},
    )
    assert res_en.status_code == 200
    assert "preview code" in res_en.json()["message"].lower()

    res_tw = local_client.post(
        "/api/auth/email/request-code",
        json={"email": "tw-user@example.com", "lang": "zh-TW"},
    )
    assert res_tw.status_code == 200
    assert "驗證碼" in res_tw.json()["message"]

    bad_en = local_client.post(
        "/api/auth/email/request-code",
        json={"email": "invalid-email", "lang": "en"},
    )
    assert bad_en.status_code == 400
    assert "valid email" in bad_en.json()["detail"].lower()

    captured: list[str] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float = 10.0) -> None:
            self.host = host

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *args) -> None:
            return None

        def starttls(self) -> None:
            return None

        def login(self, user: str, pwd: str) -> None:
            return None

        def send_message(self, msg) -> None:
            captured.append(f"{msg['Subject']}\n{msg.get_content()}")

    monkeypatch.setattr("packages.crypto_core.oauth_providers.smtplib.SMTP", FakeSMTP)
    cfg = AuthConfig(smtp_host="smtp.example.com", smtp_port=587, smtp_use_tls=True)

    assert send_email_otp(cfg, "a@example.com", "123456", lang="en") == (True, None)
    assert send_email_otp(cfg, "a@example.com", "654321", lang="zh-TW") == (True, None)
    assert send_email_otp(cfg, "a@example.com", "112233", lang="zh-CN") == (True, None)

    assert "CryptoMe Verification Code: 123456" in captured[0]
    assert "CryptoMe 登入驗證碼：654321" in captured[1]
    assert "CryptoMe 登录验证码：112233" in captured[2]
