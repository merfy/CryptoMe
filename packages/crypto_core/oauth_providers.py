"""Pluggable OAuth2 providers (Google, GitHub, WeChat) and Email OTP sender."""

from __future__ import annotations

import json
import os
import smtplib
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Callable, Mapping

HttpJsonFn = Callable[[str, str, Mapping[str, Any] | None, Mapping[str, str] | None], Any]


def _env_str(name: str, default: str | None = None) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return default
    cleaned = raw.strip()
    return cleaned if cleaned else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _default_http_json(
    method: str,
    url: str,
    data: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> Any:
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "cryptome-workbench/2.0",
    }
    if headers:
        req_headers.update(headers)

    body_bytes: bytes | None = None
    full_url = url
    if method.upper() == "GET" and data:
        qs = urllib.parse.urlencode({k: v for k, v in data.items() if v is not None})
        full_url = f"{url}?{qs}" if qs else url
    elif method.upper() == "POST" and data is not None:
        if req_headers.get("Content-Type") == "application/json":
            body_bytes = json.dumps(data).encode("utf-8")
        else:
            req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
            body_bytes = urllib.parse.urlencode(
                {k: v for k, v in data.items() if v is not None}
            ).encode("utf-8")

    req = urllib.request.Request(
        full_url,
        data=body_bytes,
        headers=req_headers,
        method=method.upper(),
    )
    with urllib.request.urlopen(req, timeout=12.0) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


@dataclass(frozen=True)
class AuthConfig:
    public_base_url: str = "http://127.0.0.1:8000"
    session_cookie_name: str = "cryptome_session"
    session_ttl_days: int = 14
    cookie_secure: bool = False
    allow_dev_login: bool = True
    admin_emails: tuple[str, ...] = ()
    google_client_id: str | None = None
    google_client_secret: str | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None
    wechat_app_id: str | None = None
    wechat_app_secret: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_pass: str | None = None
    smtp_from: str | None = None
    smtp_use_tls: bool = True

    @classmethod
    def from_env(cls, *, public_mode: bool = False) -> "AuthConfig":
        base_url = (_env_str("CRYPTOME_PUBLIC_BASE_URL", "http://127.0.0.1:8000") or "http://127.0.0.1:8000").rstrip("/")
        raw_admins = _env_str("CRYPTOME_ADMIN_EMAILS", "") or ""
        admin_emails = tuple(
            e.strip().lower() for e in raw_admins.split(",") if e.strip()
        )
        try:
            smtp_port = int(_env_str("CRYPTOME_SMTP_PORT", "587") or "587")
        except ValueError:
            smtp_port = 587

        return cls(
            public_base_url=base_url,
            session_cookie_name=_env_str("CRYPTOME_SESSION_COOKIE", "cryptome_session") or "cryptome_session",
            session_ttl_days=14,
            cookie_secure=base_url.startswith("https://"),
            allow_dev_login=not public_mode,
            admin_emails=admin_emails,
            google_client_id=_env_str("CRYPTOME_GOOGLE_CLIENT_ID"),
            google_client_secret=_env_str("CRYPTOME_GOOGLE_CLIENT_SECRET"),
            github_client_id=_env_str("CRYPTOME_GITHUB_CLIENT_ID"),
            github_client_secret=_env_str("CRYPTOME_GITHUB_CLIENT_SECRET"),
            wechat_app_id=_env_str("CRYPTOME_WECHAT_APP_ID"),
            wechat_app_secret=_env_str("CRYPTOME_WECHAT_APP_SECRET"),
            smtp_host=_env_str("CRYPTOME_SMTP_HOST"),
            smtp_port=smtp_port,
            smtp_user=_env_str("CRYPTOME_SMTP_USER"),
            smtp_pass=_env_str("CRYPTOME_SMTP_PASS"),
            smtp_from=_env_str("CRYPTOME_SMTP_FROM"),
            smtp_use_tls=_env_bool("CRYPTOME_SMTP_TLS", True),
        )


@dataclass(frozen=True)
class OAuthProfile:
    provider: str
    provider_uid: str
    display_name: str
    email: str | None
    avatar_url: str | None


class BaseOAuthProvider:
    name: str = ""

    def __init__(self, cfg: AuthConfig, http_json: HttpJsonFn | None = None) -> None:
        self.cfg = cfg
        self._http = http_json or _default_http_json

    @property
    def is_configured(self) -> bool:
        return False

    def authorize_url(self, state: str, redirect_uri: str) -> str:
        raise NotImplementedError

    def exchange_and_fetch_profile(self, code: str, redirect_uri: str) -> OAuthProfile:
        raise NotImplementedError


class GoogleOAuthProvider(BaseOAuthProvider):
    name = "google"

    @property
    def is_configured(self) -> bool:
        return bool(self.cfg.google_client_id and self.cfg.google_client_secret)

    def authorize_url(self, state: str, redirect_uri: str) -> str:
        qs = urllib.parse.urlencode(
            {
                "client_id": self.cfg.google_client_id or "",
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "prompt": "select_account",
            }
        )
        return f"https://accounts.google.com/o/oauth2/v2/auth?{qs}"

    def exchange_and_fetch_profile(self, code: str, redirect_uri: str) -> OAuthProfile:
        token_resp = self._http(
            "POST",
            "https://oauth2.googleapis.com/token",
            {
                "code": code,
                "client_id": self.cfg.google_client_id,
                "client_secret": self.cfg.google_client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            None,
        )
        access_token = token_resp.get("access_token")
        if not access_token:
            raise RuntimeError("Google token exchange failed")
        info = self._http(
            "GET",
            "https://openidconnect.googleapis.com/v1/userinfo",
            None,
            {"Authorization": f"Bearer {access_token}"},
        )
        sub = str(info.get("sub") or "")
        if not sub:
            raise RuntimeError("Google userinfo missing sub")
        return OAuthProfile(
            provider="google",
            provider_uid=sub,
            display_name=str(info.get("name") or info.get("email") or f"Google-{sub[:6]}"),
            email=info.get("email"),
            avatar_url=info.get("picture"),
        )


class GitHubOAuthProvider(BaseOAuthProvider):
    name = "github"

    @property
    def is_configured(self) -> bool:
        return bool(self.cfg.github_client_id and self.cfg.github_client_secret)

    def authorize_url(self, state: str, redirect_uri: str) -> str:
        qs = urllib.parse.urlencode(
            {
                "client_id": self.cfg.github_client_id or "",
                "redirect_uri": redirect_uri,
                "scope": "read:user user:email",
                "state": state,
            }
        )
        return f"https://github.com/login/oauth/authorize?{qs}"

    def exchange_and_fetch_profile(self, code: str, redirect_uri: str) -> OAuthProfile:
        token_resp = self._http(
            "POST",
            "https://github.com/login/oauth/access_token",
            {
                "client_id": self.cfg.github_client_id,
                "client_secret": self.cfg.github_client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
            },
            {"Accept": "application/json"},
        )
        access_token = token_resp.get("access_token")
        if not access_token:
            raise RuntimeError("GitHub token exchange failed")
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github+json",
        }
        info = self._http("GET", "https://api.github.com/user", None, headers)
        uid = str(info.get("id") or "")
        if not uid:
            raise RuntimeError("GitHub user missing id")

        email = info.get("email")
        if not email:
            try:
                emails = self._http("GET", "https://api.github.com/user/emails", None, headers)
                primary = next(
                    (e for e in (emails or []) if e.get("primary") and e.get("verified")),
                    None,
                )
                if primary:
                    email = primary.get("email")
            except Exception:
                email = None

        return OAuthProfile(
            provider="github",
            provider_uid=uid,
            display_name=str(info.get("name") or info.get("login") or f"GitHub-{uid}"),
            email=email,
            avatar_url=info.get("avatar_url"),
        )


class WeChatOAuthProvider(BaseOAuthProvider):
    """WeChat Open Platform website QR login (requires enterprise AppID/Secret)."""

    name = "wechat"

    @property
    def is_configured(self) -> bool:
        return bool(self.cfg.wechat_app_id and self.cfg.wechat_app_secret)

    def authorize_url(self, state: str, redirect_uri: str) -> str:
        qs = urllib.parse.urlencode(
            {
                "appid": self.cfg.wechat_app_id or "",
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "snsapi_login",
                "state": state,
            }
        )
        return f"https://open.weixin.qq.com/connect/qrconnect?{qs}#wechat_redirect"

    def exchange_and_fetch_profile(self, code: str, redirect_uri: str) -> OAuthProfile:
        token_resp = self._http(
            "GET",
            "https://api.weixin.qq.com/sns/oauth2/access_token",
            {
                "appid": self.cfg.wechat_app_id,
                "secret": self.cfg.wechat_app_secret,
                "code": code,
                "grant_type": "authorization_code",
            },
            None,
        )
        access_token = token_resp.get("access_token")
        openid = token_resp.get("openid")
        if not access_token or not openid:
            raise RuntimeError("WeChat token exchange failed")
        info = self._http(
            "GET",
            "https://api.weixin.qq.com/sns/userinfo",
            {"access_token": access_token, "openid": openid, "lang": "zh_CN"},
            None,
        )
        uid = str(info.get("unionid") or info.get("openid") or openid)
        return OAuthProfile(
            provider="wechat",
            provider_uid=uid,
            display_name=str(info.get("nickname") or f"微信用户-{uid[-6:]}"),
            email=None,
            avatar_url=info.get("headimgurl"),
        )


def build_oauth_providers(
    cfg: AuthConfig,
    http_json: HttpJsonFn | None = None,
) -> dict[str, BaseOAuthProvider]:
    return {
        "google": GoogleOAuthProvider(cfg, http_json=http_json),
        "github": GitHubOAuthProvider(cfg, http_json=http_json),
        "wechat": WeChatOAuthProvider(cfg, http_json=http_json),
    }


def _normalize_otp_lang(lang: str | None) -> str:
    norm = (lang or "zh-CN").strip().lower()
    if norm.startswith("en"):
        return "en"
    if any(tok in norm for tok in ("tw", "hk", "mo", "hant")):
        return "zh-TW"
    return "zh-CN"


def send_email_otp(
    cfg: AuthConfig, email: str, code: str, lang: str = "zh-CN"
) -> tuple[bool, str | None]:
    """Send 6-digit login code via SMTP if configured; returns (sent, error_detail)."""
    if not cfg.smtp_host:
        return (False, "smtp_not_configured")

    otp_lang = _normalize_otp_lang(lang)
    msg = EmailMessage()
    sender = cfg.smtp_from or cfg.smtp_user or "noreply@cryptome.local"
    if otp_lang == "en":
        msg["Subject"] = f"CryptoMe Verification Code: {code}"
        body_text = (
            f"Your CryptoMe Quant Workbench sign-in verification code is: {code}\n\n"
            "This code is valid for 10 minutes. If you did not request this, please ignore this email."
        )
    elif otp_lang == "zh-TW":
        msg["Subject"] = f"CryptoMe 登入驗證碼：{code}"
        body_text = (
            f"您的 CryptoMe 量化工作台登入驗證碼為：{code}\n\n"
            "驗證碼 10 分鐘內有效，如非本人操作請忽略本郵件。"
        )
    else:
        msg["Subject"] = f"CryptoMe 登录验证码：{code}"
        body_text = (
            f"您的 CryptoMe 量化工作台登录验证码为：{code}\n\n"
            "验证码 10 分钟内有效，如非本人操作请忽略本邮件。"
        )
    msg["From"] = sender
    msg["To"] = email
    msg.set_content(body_text)

    try:
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10.0) as server:
            if cfg.smtp_use_tls:
                server.starttls()
            if cfg.smtp_user and cfg.smtp_pass:
                server.login(cfg.smtp_user, cfg.smtp_pass)
            server.send_message(msg)
        return (True, None)
    except Exception as exc:  # noqa: BLE001
        return (False, str(exc)[:200])
