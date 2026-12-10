"""Authentication endpoints: OAuth2 (Google/GitHub/WeChat), Email OTP, and local dev login."""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from crypto_core.auth_store import AuthStore, AuthUser
from crypto_core.oauth_providers import (
    AuthConfig,
    build_oauth_providers,
    send_email_otp,
)
from crypto_core.runtime_config import RuntimeConfig

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class EmailRequestCodeBody(BaseModel):
    email: str
    lang: str = "zh-CN"


class EmailVerifyCodeBody(BaseModel):
    email: str
    code: str


class DevLoginBody(BaseModel):
    display_name: str = "本地开发者"
    email: str = "dev@cryptome.local"


def resolve_current_user(
    request: Request,
    store: AuthStore,
    auth_cfg: AuthConfig,
) -> AuthUser | None:
    session_id = request.cookies.get(auth_cfg.session_cookie_name)
    if not session_id:
        return None
    return store.get_user_by_session(session_id)


def _set_session_cookie(
    response: Response,
    session_id: str,
    auth_cfg: AuthConfig,
) -> None:
    response.set_cookie(
        key=auth_cfg.session_cookie_name,
        value=session_id,
        max_age=auth_cfg.session_ttl_days * 86400,
        httponly=True,
        samesite="lax",
        secure=auth_cfg.cookie_secure,
        path="/",
    )


def build_auth_router(
    store: AuthStore,
    auth_cfg: AuthConfig,
    runtime_cfg: RuntimeConfig,
) -> APIRouter:
    router = APIRouter(prefix="/api/auth", tags=["auth"])
    providers = build_oauth_providers(auth_cfg)

    @router.get("/providers")
    def list_providers() -> dict[str, Any]:
        return {
            "public_mode": runtime_cfg.public_mode,
            "providers": [
                {
                    "id": "email_otp",
                    "label": "邮箱验证码登录",
                    "enabled": True,
                    "note": "支持国内手机/微信内置浏览器直接登录"
                    if auth_cfg.smtp_host
                    else "本地开发模式：验证码将直接显示在页面",
                },
                {
                    "id": "google",
                    "label": "Google 账号",
                    "enabled": providers["google"].is_configured,
                    "note": "海外浏览器一键登录"
                    if providers["google"].is_configured
                    else "需配置 CRYPTOME_GOOGLE_CLIENT_ID/SECRET",
                },
                {
                    "id": "github",
                    "label": "GitHub 账号",
                    "enabled": providers["github"].is_configured,
                    "note": "开发者常用一键登录"
                    if providers["github"].is_configured
                    else "需配置 CRYPTOME_GITHUB_CLIENT_ID/SECRET",
                },
                {
                    "id": "wechat",
                    "label": "微信扫码",
                    "enabled": providers["wechat"].is_configured,
                    "note": "微信开放平台网站应用扫码"
                    if providers["wechat"].is_configured
                    else "需企业资质配置 CRYPTOME_WECHAT_APP_ID/SECRET",
                },
                {
                    "id": "dev_login",
                    "label": "本地模拟登录",
                    "enabled": auth_cfg.allow_dev_login and not runtime_cfg.public_mode,
                    "note": "仅本地开发测试多用户隔离使用",
                },
            ],
        }

    @router.get("/me")
    def get_me(request: Request) -> dict[str, Any]:
        user = resolve_current_user(request, store, auth_cfg)
        return {
            "authenticated": user is not None,
            "user": user.to_dict() if user else None,
            "public_mode": runtime_cfg.public_mode,
        }

    @router.get("/login/{provider}")
    def oauth_login(
        provider: Literal["google", "github", "wechat"],
        next: str = Query(default="/overview"),
    ) -> RedirectResponse:
        impl = providers.get(provider)
        if impl is None or not impl.is_configured:
            raise HTTPException(
                status_code=503,
                detail=f"{provider} 登录尚未配置客户端密钥",
            )
        state = store.create_oauth_state(provider, next_path=next)
        redirect_uri = f"{auth_cfg.public_base_url}/api/auth/callback/{provider}"
        return RedirectResponse(url=impl.authorize_url(state, redirect_uri), status_code=302)

    @router.get("/callback/{provider}")
    def oauth_callback(
        provider: Literal["google", "github", "wechat"],
        request: Request,
        code: str | None = Query(default=None),
        state: str | None = Query(default=None),
    ) -> RedirectResponse:
        impl = providers.get(provider)
        if impl is None or not impl.is_configured:
            raise HTTPException(status_code=503, detail=f"{provider} 登录未配置")
        next_path = store.consume_oauth_state(state, provider)
        if next_path is None or not code:
            raise HTTPException(status_code=400, detail="OAuth 状态校验失败或授权码缺失")

        redirect_uri = f"{auth_cfg.public_base_url}/api/auth/callback/{provider}"
        try:
            profile = impl.exchange_and_fetch_profile(code, redirect_uri)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"{provider} 登录换取用户信息失败: {exc}") from exc

        user = store.upsert_oauth_user(
            provider=profile.provider,
            provider_uid=profile.provider_uid,
            display_name=profile.display_name,
            email=profile.email,
            avatar_url=profile.avatar_url,
            admin_emails=auth_cfg.admin_emails,
        )
        session_id = store.create_session(
            user.id,
            ttl_days=auth_cfg.session_ttl_days,
            user_agent=request.headers.get("user-agent", ""),
        )
        target = f"/#{next_path}" if next_path.startswith("/") else "/#/overview"
        resp = RedirectResponse(url=target, status_code=302)
        _set_session_cookie(resp, session_id, auth_cfg)
        return resp

    @router.post("/email/request-code")
    def request_email_code(body: EmailRequestCodeBody) -> dict[str, Any]:
        lang_norm = (body.lang or "zh-CN").strip().lower()
        is_en = lang_norm.startswith("en")
        is_tw = (not is_en) and any(tok in lang_norm for tok in ("tw", "hk", "mo", "hant"))

        email = body.email.strip().lower()
        if not _EMAIL_RE.match(email):
            detail = (
                "Please enter a valid email address"
                if is_en
                else ("請輸入有效的郵箱地址" if is_tw else "请输入有效的邮箱地址")
            )
            raise HTTPException(status_code=400, detail=detail)
        try:
            code = store.create_email_otp(email)
        except ValueError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc

        sent, err_detail = send_email_otp(auth_cfg, email, code, lang=body.lang)
        if sent:
            msg = (
                "Verification code sent to your email (valid for 10 min)"
                if is_en
                else ("驗證碼已發送至郵箱，10 分鐘內有效" if is_tw else "验证码已发送至邮箱，10 分钟内有效")
            )
            return {
                "ok": True,
                "sent": True,
                "message": msg,
            }
        if not runtime_cfg.public_mode:
            msg = (
                "Local SMTP not configured; generated dev preview code"
                if is_en
                else ("本地未配置 SMTP，已生成開發預覽驗證碼" if is_tw else "本地未配置 SMTP，已生成开发预览验证码")
            )
            return {
                "ok": True,
                "sent": False,
                "dev_preview_code": code,
                "message": msg,
            }
        detail = (
            f"Email delivery service unavailable ({err_detail or 'smtp_error'})"
            if is_en
            else (
                f"郵件發送服務暫不可用（{err_detail or 'smtp_error'}）"
                if is_tw
                else f"邮件发送服务暂不可用（{err_detail or 'smtp_error'}）"
            )
        )
        raise HTTPException(status_code=503, detail=detail)

    @router.post("/email/verify-code")
    def verify_email_code(
        body: EmailVerifyCodeBody,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        user = store.verify_email_otp(
            body.email,
            body.code,
            admin_emails=auth_cfg.admin_emails,
        )
        if user is None:
            raise HTTPException(status_code=400, detail="验证码无效或已过期")
        session_id = store.create_session(
            user.id,
            ttl_days=auth_cfg.session_ttl_days,
            user_agent=request.headers.get("user-agent", ""),
        )
        _set_session_cookie(response, session_id, auth_cfg)
        return {"authenticated": True, "user": user.to_dict()}

    @router.post("/dev-login")
    def dev_login(
        body: DevLoginBody,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        if runtime_cfg.public_mode or not auth_cfg.allow_dev_login:
            raise HTTPException(status_code=403, detail="公开模式下禁用模拟登录")
        email = body.email.strip().lower() or "dev@cryptome.local"
        user = store.upsert_oauth_user(
            provider="dev",
            provider_uid=email,
            display_name=body.display_name.strip() or "本地开发者",
            email=email,
            admin_emails=auth_cfg.admin_emails,
        )
        session_id = store.create_session(
            user.id,
            ttl_days=auth_cfg.session_ttl_days,
            user_agent=request.headers.get("user-agent", ""),
        )
        _set_session_cookie(response, session_id, auth_cfg)
        return {"authenticated": True, "user": user.to_dict()}

    @router.post("/logout")
    def logout(request: Request, response: Response) -> dict[str, Any]:
        session_id = request.cookies.get(auth_cfg.session_cookie_name)
        store.delete_session(session_id)
        response.delete_cookie(key=auth_cfg.session_cookie_name, path="/")
        return {"ok": True, "authenticated": False}

    return router
