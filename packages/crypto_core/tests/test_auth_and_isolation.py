from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from crypto_core.auth_store import AuthStore
from crypto_core.execution import OrderIntent, PaperBroker, RiskConfig, RiskGuardrails
from crypto_core.oauth_providers import (
    AuthConfig,
    GitHubOAuthProvider,
    GoogleOAuthProvider,
    WeChatOAuthProvider,
)


def test_auth_store_oauth_linking_sessions_and_otp(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "users.db")

    # Upsert Google user then GitHub with same email -> links to same user
    u1 = store.upsert_oauth_user(
        provider="google",
        provider_uid="g-123",
        display_name="Alice",
        email="Alice@Example.com",
        avatar_url="https://example.com/a.png",
        admin_emails=("alice@example.com",),
    )
    assert u1.role == "admin"
    assert u1.providers == ("google",)

    u2 = store.upsert_oauth_user(
        provider="github",
        provider_uid="gh-456",
        display_name="AliceGH",
        email="alice@example.com",
        admin_emails=("alice@example.com",),
    )
    assert u2.id == u1.id
    assert set(u2.providers) == {"github", "google"}

    # Sessions
    sid = store.create_session(u1.id, ttl_days=7, user_agent="pytest")
    loaded = store.get_user_by_session(sid)
    assert loaded is not None and loaded.id == u1.id
    store.delete_session(sid)
    assert store.get_user_by_session(sid) is None

    # OAuth state consume once
    state = store.create_oauth_state("github", next_path="/paper")
    assert store.consume_oauth_state(state, "google") is None
    state2 = store.create_oauth_state("github", next_path="/paper")
    assert store.consume_oauth_state(state2, "github") == "/paper"
    assert store.consume_oauth_state(state2, "github") is None

    # Email OTP single-use & rate limit
    code = store.create_email_otp("bob@example.com")
    assert len(code) == 6
    assert store.verify_email_otp("bob@example.com", "000000") is None
    bob = store.verify_email_otp("bob@example.com", code)
    assert bob is not None
    assert bob.email == "bob@example.com"
    assert bob.role == "user"
    assert store.verify_email_otp("bob@example.com", code) is None

    for _ in range(4):
        store.create_email_otp("bob@example.com")
    with pytest.raises(ValueError):
        store.create_email_otp("bob@example.com")


def test_oauth_providers_authorize_and_exchange() -> None:
    cfg = AuthConfig(
        google_client_id="gid",
        google_client_secret="gsec",
        github_client_id="ghid",
        github_client_secret="ghsec",
        wechat_app_id="wxid",
        wechat_app_secret="wxsec",
    )

    def mock_http(method: str, url: str, data, headers):
        if "oauth2.googleapis.com/token" in url:
            return {"access_token": "g-tok"}
        if "googleapis.com/v1/userinfo" in url:
            return {"sub": "g-99", "name": "GUser", "email": "g@example.com"}
        if "github.com/login/oauth/access_token" in url:
            return {"access_token": "gh-tok"}
        if "api.github.com/user/emails" in url:
            return [{"email": "gh@example.com", "primary": True, "verified": True}]
        if "api.github.com/user" in url:
            return {"id": 77, "login": "ghuser"}
        if "api.weixin.qq.com/sns/oauth2/access_token" in url:
            return {"access_token": "wx-tok", "openid": "wx-open-1"}
        if "api.weixin.qq.com/sns/userinfo" in url:
            return {"openid": "wx-open-1", "unionid": "wx-u-1", "nickname": "微信小明"}
        raise AssertionError(url)

    g = GoogleOAuthProvider(cfg, http_json=mock_http)
    assert "accounts.google.com" in g.authorize_url("st1", "http://localhost/cb")
    gp = g.exchange_and_fetch_profile("code1", "http://localhost/cb")
    assert gp.provider_uid == "g-99" and gp.email == "g@example.com"

    gh = GitHubOAuthProvider(cfg, http_json=mock_http)
    ghp = gh.exchange_and_fetch_profile("code2", "http://localhost/cb")
    assert ghp.provider_uid == "77" and ghp.email == "gh@example.com"

    wx = WeChatOAuthProvider(cfg, http_json=mock_http)
    wxp = wx.exchange_and_fetch_profile("code3", "http://localhost/cb")
    assert wxp.provider_uid == "wx-u-1" and wxp.display_name == "微信小明"


def test_paper_broker_multi_user_isolation_and_legacy_migration(tmp_path: Path) -> None:
    db_path = tmp_path / "paper.db"
    # Simulate legacy single-user DB before migration
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE account (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                initial_equity_usd REAL NOT NULL,
                cash_usd REAL NOT NULL,
                realized_pnl_usd REAL NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO account VALUES (1, 10000.0, 9500.0, 120.0, '2026-12-01T00:00:00+00:00');
            CREATE TABLE positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, side TEXT NOT NULL, quantity REAL NOT NULL,
                entry_price REAL NOT NULL, current_price REAL NOT NULL, stop_price REAL,
                notional_usd REAL NOT NULL, entry_fee_usd REAL NOT NULL,
                source_project TEXT NOT NULL, strategy_id TEXT NOT NULL,
                opened_at TEXT NOT NULL, notes TEXT NOT NULL
            );
            CREATE TABLE trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, side TEXT NOT NULL, quantity REAL NOT NULL,
                entry_price REAL NOT NULL, exit_price REAL NOT NULL, realized_pnl_usd REAL NOT NULL,
                fee_usd REAL NOT NULL, r_multiple REAL, source_project TEXT NOT NULL,
                strategy_id TEXT NOT NULL, opened_at TEXT NOT NULL, closed_at TEXT NOT NULL,
                close_reason TEXT NOT NULL
            );
            CREATE TABLE equity_curve (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL, equity_usd REAL NOT NULL,
                cash_usd REAL NOT NULL, unrealized_pnl_usd REAL NOT NULL
            );
            """
        )

    guardrails = RiskGuardrails(RiskConfig(stop_file_path=tmp_path / "STOP"))
    local_broker = PaperBroker(db_path, user_id="local", guardrails=guardrails)
    assert local_broker.summary().cash_usd == 9500.0
    assert local_broker.summary().realized_pnl_usd == 120.0

    user_a = PaperBroker(db_path, user_id="usr_a", guardrails=guardrails)
    user_b = PaperBroker(db_path, user_id="usr_b", guardrails=guardrails)

    assert user_a.summary().cash_usd == 10_000.0
    assert user_b.summary().cash_usd == 10_000.0

    # User A places order and sets STOP; User B must remain unaffected
    res_a = user_a.submit_order(OrderIntent(symbol="BTCUSDT", side="buy", notional_usd=500.0, price=50_000.0))
    assert res_a.accepted is True
    assert user_a.summary().open_positions_count == 1
    assert user_b.summary().open_positions_count == 0

    user_a.set_stopped(True)
    assert user_a.is_stopped() is True
    assert user_b.is_stopped() is False
    assert local_broker.is_stopped() is False

    res_b = user_b.submit_order(OrderIntent(symbol="ETHUSDT", side="buy", notional_usd=500.0, price=3000.0))
    assert res_b.accepted is True
    pos_b_id = res_b.position.id
    trade_b = user_b.close_position(pos_b_id, 3100.0)
    assert trade_b.symbol == "ETHUSDT"
    assert len(user_b.list_trades()) == 1
    assert len(user_a.list_trades()) == 0
