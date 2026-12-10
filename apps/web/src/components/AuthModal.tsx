import { Mail, ShieldCheck, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { localizeAuthProvider } from "../i18n/domainLabels";
import type { AuthProviderInfo, AuthUser } from "../types";

interface AuthModalProps {
  open: boolean;
  onClose: () => void;
  providers: AuthProviderInfo[];
  onAuthenticated: (user: AuthUser) => void;
}

export function AuthModal({ open, onClose, providers, onAuthenticated }: AuthModalProps) {
  const { locale, t } = useI18n();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [codeSent, setCodeSent] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [devPreviewCode, setDevPreviewCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (countdown <= 0) return;
    const timer = window.setTimeout(() => setCountdown((c) => Math.max(0, c - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [countdown]);

  if (!open) return null;

  const oauthList = providers.filter((p) =>
    p.id === "google" || p.id === "github" || p.id === "wechat",
  );
  const devProvider = providers.find((p) => p.id === "dev_login");

  async function handleRequestCode() {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await api.requestEmailCode(email, locale);
      setCodeSent(true);
      setCountdown(60);
      setNotice(res.message);
      setDevPreviewCode(res.dev_preview_code ?? null);
      if (res.dev_preview_code) {
        setCode(res.dev_preview_code);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("发送验证码失败", "Failed to send verification code"));
    } finally {
      setBusy(false);
    }
  }

  async function handleVerifyCode(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await api.verifyEmailCode(email, code);
      onAuthenticated(res.user);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("验证码校验失败", "Invalid or expired code"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDevLogin(displayName: string, devEmail: string) {
    setError(null);
    setBusy(true);
    try {
      const res = await api.devLogin(displayName, devEmail);
      onAuthenticated(res.user);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("模拟登录失败", "Dev login failed"));
    } finally {
      setBusy(false);
    }
  }

  function startOAuth(providerId: string) {
    const hashRoute = window.location.hash.replace(/^#/, "") || "/overview";
    const next = hashRoute.startsWith("/") ? hashRoute : "/overview";
    window.location.href = `/api/auth/login/${providerId}?next=${encodeURIComponent(next)}`;
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <div className="page-eyebrow" style={{ marginBottom: 2 }}>
              CRYPTOME ACCOUNT
            </div>
            <h2 style={{ margin: 0, fontSize: 18 }}>{t("登录 / 注册 CryptoMe", "Sign In / Sign Up")}</h2>
          </div>
          <button className="btn btn-sm" onClick={onClose} aria-label={t("关闭", "Close")}>
            <X size={14} />
          </button>
        </div>

        <p style={{ margin: "6px 0 14px", fontSize: 13, color: "var(--body)" }}>
          {t(
            "登录后可保存自选关注币种，并解锁独立的 $10,000 模拟盘与风控账本。",
            "Sign in to sync your watchlist across devices and unlock an isolated $10,000 paper trading ledger.",
          )}
        </p>

        {error && (
          <div className="banner banner-danger" style={{ marginBottom: 12 }}>
            {error}
          </div>
        )}
        {notice && (
          <div className="banner banner-info" style={{ marginBottom: 12 }}>
            <div>
              <div>{notice}</div>
              {devPreviewCode && (
                <div className="mono" style={{ marginTop: 4, fontWeight: 600 }}>
                  {t("开发验证码：", "Dev Code: ")}{devPreviewCode}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Email OTP (Default primary method for mobile & China networks) */}
        <form onSubmit={handleVerifyCode} className="auth-section">
          <div className="auth-section-title">
            <Mail size={14} />
            <span>{t("邮箱验证码登录（推荐，手机/微信内置浏览器可用）", "Email Verification Code (Works everywhere)")}</span>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <input
              className="input"
              type="email"
              required
              placeholder={t("输入邮箱，例如 name@example.com", "Enter email, e.g. name@example.com")}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              style={{ flex: 1, minWidth: 0 }}
            />
            <button
              type="button"
              className="btn"
              disabled={busy || countdown > 0 || !email.trim()}
              onClick={() => void handleRequestCode()}
            >
              {countdown > 0 ? `${countdown}s` : codeSent ? t("重发", "Resend") : t("发送验证码", "Send Code")}
            </button>
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
            <input
              className="input mono"
              type="text"
              inputMode="numeric"
              maxLength={6}
              placeholder={t("6 位数字验证码", "6-digit code")}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              style={{ flex: 1, minWidth: 0 }}
            />
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || !email.trim() || code.trim().length !== 6}
            >
              {t("验证并登录", "Verify & Sign In")}
            </button>
          </div>
        </form>

        {/* OAuth Providers */}
        <div className="auth-section" style={{ marginTop: 14 }}>
          <div className="auth-section-title">
            <ShieldCheck size={14} />
            <span>{t("第三方账号一键登录", "Single Sign-On Providers")}</span>
          </div>
          <div className="oauth-grid">
            {oauthList.map((prov) => {
              const lp = localizeAuthProvider(locale, prov);
              return (
              <button
                key={prov.id}
                type="button"
                className="btn oauth-btn"
                disabled={!prov.enabled}
                onClick={() => startOAuth(prov.id)}
                title={lp.note}
              >
                <span>{lp.label}</span>
                {!prov.enabled && (
                  <span className="badge badge-neutral" style={{ fontSize: 10 }}>
                    {t("未配置", "Not set")}
                  </span>
                )}
              </button>
              );
            })}
          </div>
        </div>

        {/* Local Dev Quick Login */}
        {devProvider?.enabled && (
          <div className="auth-section" style={{ marginTop: 14 }}>
            <div className="auth-section-title">
              <span>{t("本地测试多账号切换", "Local Dev Account Switcher")}</span>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => void handleDevLogin(t("交易员 A", "Trader A"), "trader_a@cryptome.local")}
              >
                {t("以「交易员 A」登录", "Sign in as Trader A")}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => void handleDevLogin(t("交易员 B", "Trader B"), "trader_b@cryptome.local")}
              >
                {t("以「交易员 B」登录", "Sign in as Trader B")}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
