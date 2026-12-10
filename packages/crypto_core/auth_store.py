"""SQLite WAL-backed user, OAuth identity, session, OTP, and watchlist store."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

from crypto_core.paths import DATA_DIR


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_utc().isoformat(timespec="seconds")


def _hash_otp(email: str, code: str) -> str:
    payload = f"{email.strip().lower()}:{code.strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class AuthUser:
    id: str
    display_name: str
    avatar_url: str | None
    email: str | None
    role: str
    plan: str
    providers: tuple[str, ...]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AuthStore:
    """Thread-safe per-call SQLite WAL user & session store."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DATA_DIR / "auth" / "users.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    avatar_url TEXT,
                    email TEXT,
                    role TEXT NOT NULL DEFAULT 'user',
                    plan TEXT NOT NULL DEFAULT 'free',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);

                CREATE TABLE IF NOT EXISTS user_identities (
                    provider TEXT NOT NULL,
                    provider_uid TEXT NOT NULL,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (provider, provider_uid)
                );
                CREATE INDEX IF NOT EXISTS idx_identities_user ON user_identities(user_id);

                CREATE TABLE IF NOT EXISTS user_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    user_agent TEXT NOT NULL DEFAULT '',
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_user ON user_sessions(user_id);

                CREATE TABLE IF NOT EXISTS email_otp_codes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL,
                    code_hash TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_otp_email ON email_otp_codes(email, created_at);

                CREATE TABLE IF NOT EXISTS oauth_states (
                    state TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    next_path TEXT NOT NULL DEFAULT '/overview',
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_watchlists (
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    symbol TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, symbol)
                );

                CREATE TABLE IF NOT EXISTS user_alert_subscriptions (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    channel TEXT NOT NULL DEFAULT 'webhook',
                    webhook_url TEXT NOT NULL DEFAULT '',
                    telegram_chat_id TEXT NOT NULL DEFAULT '',
                    daily_brief INTEGER NOT NULL DEFAULT 1,
                    funding_extreme_alert INTEGER NOT NULL DEFAULT 1,
                    scanner_hit_alert INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def _load_user(self, conn: sqlite3.Connection, user_id: str) -> AuthUser | None:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            return None
        id_rows = conn.execute(
            "SELECT DISTINCT provider FROM user_identities WHERE user_id = ? ORDER BY provider",
            (user_id,),
        ).fetchall()
        providers = tuple(str(r["provider"]) for r in id_rows)
        return AuthUser(
            id=str(row["id"]),
            display_name=str(row["display_name"]),
            avatar_url=row["avatar_url"],
            email=row["email"],
            role=str(row["role"]),
            plan=str(row["plan"]),
            providers=providers,
            created_at=str(row["created_at"]),
        )

    def get_user(self, user_id: str) -> AuthUser | None:
        with self._connect() as conn:
            return self._load_user(conn, user_id)

    def upsert_oauth_user(
        self,
        *,
        provider: str,
        provider_uid: str,
        display_name: str,
        email: str | None = None,
        avatar_url: str | None = None,
        admin_emails: Sequence[str] = (),
    ) -> AuthUser:
        prov = provider.strip().lower()
        uid = provider_uid.strip()
        norm_email = email.strip().lower() if email and email.strip() else None
        admin_set = {e.strip().lower() for e in admin_emails if e.strip()}
        desired_role = "admin" if (norm_email and norm_email in admin_set) else "user"
        clean_name = display_name.strip() or (norm_email.split("@")[0] if norm_email else uid)
        now = _now_iso()

        with self._connect() as conn:
            existing_id = conn.execute(
                "SELECT user_id FROM user_identities WHERE provider = ? AND provider_uid = ?",
                (prov, uid),
            ).fetchone()
            user_id: str | None = str(existing_id["user_id"]) if existing_id else None

            if user_id is None and norm_email is not None:
                by_email = conn.execute(
                    "SELECT id FROM users WHERE LOWER(email) = ?",
                    (norm_email,),
                ).fetchone()
                if by_email is not None:
                    user_id = str(by_email["id"])

            if user_id is None:
                user_id = f"usr_{uuid.uuid4().hex[:16]}"
                conn.execute(
                    """
                    INSERT INTO users (id, display_name, avatar_url, email, role, plan, created_at)
                    VALUES (?, ?, ?, ?, ?, 'free', ?)
                    """,
                    (user_id, clean_name, avatar_url, norm_email, desired_role, now),
                )
            else:
                if desired_role == "admin":
                    conn.execute(
                        "UPDATE users SET role = 'admin' WHERE id = ?",
                        (user_id,),
                    )
                if avatar_url:
                    conn.execute(
                        "UPDATE users SET avatar_url = COALESCE(avatar_url, ?) WHERE id = ?",
                        (avatar_url, user_id),
                    )
                if norm_email:
                    conn.execute(
                        "UPDATE users SET email = COALESCE(email, ?) WHERE id = ?",
                        (norm_email, user_id),
                    )

            conn.execute(
                """
                INSERT OR IGNORE INTO user_identities (provider, provider_uid, user_id, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (prov, uid, user_id, now),
            )
            user = self._load_user(conn, user_id)
            assert user is not None
            return user

    def create_session(
        self,
        user_id: str,
        *,
        ttl_days: int = 14,
        user_agent: str = "",
    ) -> str:
        session_id = secrets.token_urlsafe(32)
        now = _now_utc()
        expires = (now + timedelta(days=max(1, ttl_days))).isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_sessions (session_id, user_id, user_agent, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, user_id, user_agent[:240], expires, now.isoformat(timespec="seconds")),
            )
        return session_id

    def get_user_by_session(self, session_id: str | None) -> AuthUser | None:
        if not session_id or not session_id.strip():
            return None
        now_iso = _now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT user_id, expires_at FROM user_sessions WHERE session_id = ?",
                (session_id.strip(),),
            ).fetchone()
            if row is None:
                return None
            if str(row["expires_at"]) <= now_iso:
                conn.execute("DELETE FROM user_sessions WHERE session_id = ?", (session_id.strip(),))
                return None
            return self._load_user(conn, str(row["user_id"]))

    def delete_session(self, session_id: str | None) -> None:
        if not session_id:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM user_sessions WHERE session_id = ?", (session_id.strip(),))

    def create_oauth_state(
        self,
        provider: str,
        *,
        next_path: str = "/overview",
        ttl_sec: int = 600,
    ) -> str:
        state = secrets.token_urlsafe(24)
        now = _now_utc()
        expires = (now + timedelta(seconds=max(60, ttl_sec))).isoformat(timespec="seconds")
        clean_next = next_path if next_path.startswith("/") else "/overview"
        with self._connect() as conn:
            conn.execute("DELETE FROM oauth_states WHERE expires_at <= ?", (now.isoformat(timespec="seconds"),))
            conn.execute(
                """
                INSERT INTO oauth_states (state, provider, next_path, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (state, provider.strip().lower(), clean_next, expires, now.isoformat(timespec="seconds")),
            )
        return state

    def consume_oauth_state(self, state: str | None, provider: str) -> str | None:
        if not state:
            return None
        now_iso = _now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT next_path, expires_at FROM oauth_states WHERE state = ? AND provider = ?",
                (state.strip(), provider.strip().lower()),
            ).fetchone()
            conn.execute("DELETE FROM oauth_states WHERE state = ?", (state.strip(),))
            if row is None or str(row["expires_at"]) <= now_iso:
                return None
            return str(row["next_path"])

    def create_email_otp(self, email: str, *, ttl_sec: int = 600) -> str:
        norm_email = email.strip().lower()
        now = _now_utc()
        window_start = (now - timedelta(minutes=10)).isoformat(timespec="seconds")
        expires = (now + timedelta(seconds=max(60, ttl_sec))).isoformat(timespec="seconds")
        code = f"{secrets.randbelow(1_000_000):06d}"

        with self._connect() as conn:
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM email_otp_codes WHERE email = ? AND created_at >= ?",
                (norm_email, window_start),
            ).fetchone()
            if cnt_row is not None and int(cnt_row["cnt"]) >= 5:
                raise ValueError("发送过于频繁，请 10 分钟后再试")
            conn.execute(
                """
                INSERT INTO email_otp_codes (email, code_hash, expires_at, used, created_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (norm_email, _hash_otp(norm_email, code), expires, now.isoformat(timespec="seconds")),
            )
        return code

    def verify_email_otp(
        self,
        email: str,
        code: str,
        *,
        admin_emails: Sequence[str] = (),
    ) -> AuthUser | None:
        norm_email = email.strip().lower()
        clean_code = code.strip()
        if not norm_email or len(clean_code) != 6:
            return None
        now_iso = _now_iso()
        expected_hash = _hash_otp(norm_email, clean_code)

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, code_hash, expires_at
                FROM email_otp_codes
                WHERE email = ? AND used = 0
                ORDER BY id DESC
                LIMIT 1
                """,
                (norm_email,),
            ).fetchone()
            if row is None:
                return None
            if str(row["expires_at"]) <= now_iso:
                conn.execute("UPDATE email_otp_codes SET used = 1 WHERE id = ?", (row["id"],))
                return None
            if not secrets.compare_digest(str(row["code_hash"]), expected_hash):
                return None
            conn.execute("UPDATE email_otp_codes SET used = 1 WHERE id = ?", (row["id"],))

        return self.upsert_oauth_user(
            provider="email",
            provider_uid=norm_email,
            display_name=norm_email.split("@")[0],
            email=norm_email,
            admin_emails=admin_emails,
        )

    # -- Watchlist CRUD -------------------------------------------------

    @staticmethod
    def normalize_symbol(raw: str) -> str:
        sym = raw.strip().upper().replace("-", "").replace("/", "")
        if not sym:
            return ""
        if not sym.endswith(("USDT", "USDC", "FDUSD", "BTC", "ETH")):
            sym = f"{sym}USDT"
        return sym

    def ensure_local_user(self) -> AuthUser:
        now = _now_iso()
        with self._connect() as conn:
            existing = self._load_user(conn, "local")
            if existing is not None:
                return existing
            conn.execute(
                """
                INSERT INTO users (id, display_name, avatar_url, email, role, plan, created_at)
                VALUES ('local', '本地用户', NULL, NULL, 'admin', 'pro', ?)
                """,
                (now,),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO user_identities (provider, provider_uid, user_id, created_at)
                VALUES ('local', 'local', 'local', ?)
                """,
                (now,),
            )
            user = self._load_user(conn, "local")
            assert user is not None
            return user

    def list_watchlist(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT symbol, note, sort_order, created_at
                FROM user_watchlists
                WHERE user_id = ?
                ORDER BY sort_order ASC, created_at ASC
                """,
                (user_id,),
            ).fetchall()
        return [
            {
                "symbol": str(r["symbol"]),
                "note": str(r["note"]),
                "sort_order": int(r["sort_order"]),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]

    def add_watchlist_symbol(
        self,
        user_id: str,
        symbol: str,
        *,
        note: str = "",
        max_items: int = 20,
    ) -> dict[str, Any]:
        sym = self.normalize_symbol(symbol)
        if not sym:
            raise ValueError("交易对符号不能为空")
        now = _now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT sort_order, created_at FROM user_watchlists WHERE user_id = ? AND symbol = ?",
                (user_id, sym),
            ).fetchone()
            if existing is None:
                cnt_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM user_watchlists WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
                cnt = int(cnt_row["cnt"]) if cnt_row is not None else 0
                if cnt >= max_items:
                    raise ValueError(f"关注数量已达上限（最多 {max_items} 个）")
                max_order_row = conn.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) AS m FROM user_watchlists WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
                sort_order = (int(max_order_row["m"]) + 1) if max_order_row is not None else 0
                conn.execute(
                    """
                    INSERT INTO user_watchlists (user_id, symbol, note, sort_order, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (user_id, sym, note.strip()[:120], sort_order, now),
                )
                created_at = now
            else:
                sort_order = int(existing["sort_order"])
                created_at = str(existing["created_at"])
                if note.strip():
                    conn.execute(
                        "UPDATE user_watchlists SET note = ? WHERE user_id = ? AND symbol = ?",
                        (note.strip()[:120], user_id, sym),
                    )
        return {
            "symbol": sym,
            "note": note.strip()[:120],
            "sort_order": sort_order,
            "created_at": created_at,
        }

    def remove_watchlist_symbol(self, user_id: str, symbol: str) -> bool:
        sym = self.normalize_symbol(symbol)
        if not sym:
            return False
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM user_watchlists WHERE user_id = ? AND symbol = ?",
                (user_id, sym),
            )
            return cur.rowcount > 0

    def list_all_watched_symbols(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT symbol FROM user_watchlists ORDER BY symbol ASC"
            ).fetchall()
        return [str(r["symbol"]) for r in rows]

    # -- Alert Subscriptions --------------------------------------------

    @staticmethod
    def default_alert_subscription() -> dict[str, Any]:
        return {
            "enabled": False,
            "channel": "webhook",
            "webhook_url": "",
            "telegram_chat_id": "",
            "daily_brief": True,
            "funding_extreme_alert": True,
            "scanner_hit_alert": True,
            "updated_at": None,
        }

    def get_alert_subscription(self, user_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM user_alert_subscriptions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return self.default_alert_subscription()
        return {
            "enabled": bool(row["enabled"]),
            "channel": str(row["channel"]),
            "webhook_url": str(row["webhook_url"]),
            "telegram_chat_id": str(row["telegram_chat_id"]),
            "daily_brief": bool(row["daily_brief"]),
            "funding_extreme_alert": bool(row["funding_extreme_alert"]),
            "scanner_hit_alert": bool(row["scanner_hit_alert"]),
            "updated_at": str(row["updated_at"]),
        }

    def upsert_alert_subscription(
        self,
        user_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        channel = str(payload.get("channel") or "webhook").strip().lower()
        if channel not in {"webhook", "telegram"}:
            channel = "webhook"
        enabled = bool(payload.get("enabled", False))
        webhook_url = str(payload.get("webhook_url") or "").strip()[:400]
        telegram_chat_id = str(payload.get("telegram_chat_id") or "").strip()[:100]
        daily_brief = bool(payload.get("daily_brief", True))
        funding_extreme = bool(payload.get("funding_extreme_alert", True))
        scanner_hit = bool(payload.get("scanner_hit_alert", True))
        now = _now_iso()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_alert_subscriptions (
                    user_id, enabled, channel, webhook_url, telegram_chat_id,
                    daily_brief, funding_extreme_alert, scanner_hit_alert, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    enabled = excluded.enabled,
                    channel = excluded.channel,
                    webhook_url = excluded.webhook_url,
                    telegram_chat_id = excluded.telegram_chat_id,
                    daily_brief = excluded.daily_brief,
                    funding_extreme_alert = excluded.funding_extreme_alert,
                    scanner_hit_alert = excluded.scanner_hit_alert,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    1 if enabled else 0,
                    channel,
                    webhook_url,
                    telegram_chat_id,
                    1 if daily_brief else 0,
                    1 if funding_extreme else 0,
                    1 if scanner_hit else 0,
                    now,
                ),
            )
        return self.get_alert_subscription(user_id)
