import { Bell, LogIn, PieChart, Send, Sparkles, TrendingUp } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { EquityChart } from "../components/EquityChart";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import {
  localizeAlertDetail,
  localizeAlertPreview,
  localizePortfolioReason,
  localizePortfolioRiskLabel,
  localizeTier,
} from "../i18n/domainLabels";
import type {
  AlertSubscription,
  AlertSubscriptionResponse,
  AuthUser,
  PortfolioCheckupResponse,
  ToneKind,
  TrackRecordResponse,
} from "../types";
import { fmtPct, fmtPrice } from "../utils/format";

interface InsightsPageProps {
  watchedSymbols: Set<string>;
  onOpenCoinHub: (symbol: string) => void;
  user: AuthUser | null;
  publicMode: boolean;
  onOpenAuth: () => void;
}

type InsightsTab = "track" | "checkup" | "alerts";

function corrColor(val: number): string {
  if (val >= 0.85) return "#fde8e8";
  if (val >= 0.65) return "#fff4e5";
  if (val <= 0.35) return "#eaf7f0";
  return "#fafafa";
}

function toneBadge(tone: ToneKind | undefined): string {
  if (tone === "pos") return "badge badge-ok";
  if (tone === "neg") return "badge badge-danger";
  if (tone === "warn") return "badge badge-warn";
  return "badge badge-neutral";
}

export function InsightsPage({
  watchedSymbols,
  onOpenCoinHub,
  user,
  publicMode,
  onOpenAuth,
}: InsightsPageProps) {
  const { locale, t } = useI18n();
  const [tab, setTab] = useState<InsightsTab>("track");

  // Track Record
  const [track, setTrack] = useState<TrackRecordResponse | null>(null);
  const [trackLoading, setTrackLoading] = useState(false);

  // Portfolio Checkup
  const defaultSymbols = watchedSymbols.size >= 2
    ? Array.from(watchedSymbols)
    : ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"];
  const [checkupInput, setCheckupInput] = useState(defaultSymbols.join(","));
  const [days, setDays] = useState(90);
  const [checkup, setCheckup] = useState<PortfolioCheckupResponse | null>(null);
  const [checkupLoading, setCheckupLoading] = useState(false);

  // Alerts
  const [alertMeta, setAlertMeta] = useState<AlertSubscriptionResponse | null>(null);
  const [form, setForm] = useState<Omit<AlertSubscription, "updated_at">>({
    enabled: false,
    channel: "webhook",
    webhook_url: "",
    telegram_chat_id: "",
    daily_brief: true,
    funding_extreme_alert: true,
    scanner_hit_alert: true,
  });
  const [alertNotice, setAlertNotice] = useState<string | null>(null);
  const [alertError, setAlertError] = useState<string | null>(null);
  const [alertBusy, setAlertBusy] = useState(false);

  useEffect(() => {
    if (tab === "track" && !track && !trackLoading) {
      setTrackLoading(true);
      api
        .getTrackRecord(30)
        .then((res) => setTrack(res))
        .catch(() => setTrack(null))
        .finally(() => setTrackLoading(false));
    } else if (tab === "checkup" && !checkup && !checkupLoading) {
      void runCheckup();
    } else if (tab === "alerts") {
      api
        .getAlertSubscription()
        .then((res) => {
          setAlertMeta(res);
          setForm({
            enabled: res.subscription.enabled,
            channel: res.subscription.channel,
            webhook_url: res.subscription.webhook_url,
            telegram_chat_id: res.subscription.telegram_chat_id,
            daily_brief: res.subscription.daily_brief,
            funding_extreme_alert: res.subscription.funding_extreme_alert,
            scanner_hit_alert: res.subscription.scanner_hit_alert,
          });
        })
        .catch(() => setAlertMeta(null));
    }
  }, [tab, user?.id]);

  async function runCheckup(customSymbols?: string, customDays?: number) {
    const raw = (customSymbols ?? checkupInput)
      .split(",")
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    setCheckupLoading(true);
    try {
      const res = await api.getPortfolioCheckup(raw, customDays ?? days);
      setCheckup(res);
    } catch {
      setCheckup(null);
    } finally {
      setCheckupLoading(false);
    }
  }

  async function handleSaveAlert(e: React.FormEvent) {
    e.preventDefault();
    if (publicMode && !user) {
      onOpenAuth();
      return;
    }
    setAlertBusy(true);
    setAlertNotice(null);
    setAlertError(null);
    try {
      const res = await api.saveAlertSubscription(form);
      setAlertMeta((prev) =>
        prev
          ? { ...prev, subscription: res.subscription, preview_text: res.preview_text }
          : prev,
      );
      setAlertNotice("推送订阅配置已保存");
    } catch (err) {
      setAlertError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setAlertBusy(false);
    }
  }

  async function handleTestAlert() {
    if (publicMode && !user) {
      onOpenAuth();
      return;
    }
    setAlertBusy(true);
    setAlertNotice(null);
    setAlertError(null);
    try {
      const res = await api.sendTestAlert();
      if (res.sent) {
        setAlertNotice(localizeAlertDetail(locale, res.detail));
      } else {
        setAlertError(localizeAlertDetail(locale, res.detail));
      }
    } catch (err) {
      setAlertError(err instanceof Error ? err.message : t("测试推送失败", "Failed to send test alert"));
    } finally {
      setAlertBusy(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="page-eyebrow">INSIGHTS & TOOLS · TRANSPARENCY</div>
          <h1 className="page-title">{t("公开信号追踪 · 组合体检 · 推送订阅", "Track Record · Checkup · Alerts")}</h1>
          <p className="page-desc">
            {t(
              "历史扫描信号真实前瞻胜率统计、自选币种相关性与回撤分析，以及每日简报/异动推送配置。",
              "Historical momentum signal forward returns, portfolio correlation & drawdown checkup, and alert subscriptions.",
            )}
          </p>
        </div>

        <div className="pill-tabs">
          <button
            className={tab === "track" ? "pill-tab active" : "pill-tab"}
            onClick={() => setTab("track")}
          >
            <TrendingUp size={13} style={{ marginRight: 4, verticalAlign: "middle" }} />
            {t("信号胜率追踪", "Track Record")}
          </button>
          <button
            className={tab === "checkup" ? "pill-tab active" : "pill-tab"}
            onClick={() => setTab("checkup")}
          >
            <PieChart size={13} style={{ marginRight: 4, verticalAlign: "middle" }} />
            {t("组合相关性体检", "Portfolio Checkup")}
          </button>
          <button
            className={tab === "alerts" ? "pill-tab active" : "pill-tab"}
            onClick={() => setTab("alerts")}
          >
            <Bell size={13} style={{ marginRight: 4, verticalAlign: "middle" }} />
            {t("简报与推送", "Alerts & Briefs")}
          </button>
        </div>
      </div>

      {/* Tab 1: Signal Track Record */}
      {tab === "track" && (
        <div>
          {trackLoading && !track ? (
            <div className="card" style={{ padding: 32, textAlign: "center", color: "var(--mute)" }}>
              {t(
                "正在回溯历史动量扫描快照并计算 +1d / +3d / +7d 前瞻表现...",
                "Evaluating historical scan snapshots for +1d / +3d / +7d forward returns...",
              )}
            </div>
          ) : (
            track && (
              <>
                <div className="kpi-grid">
                  <div className="kpi-card">
                    <div className="kpi-label">{t("累计去重信号 / 扫描轮次", "UNIQUE SIGNALS / RUNS")}</div>
                    <div className="kpi-value">{track.total_signals}</div>
                    <div className="kpi-sub">{t(`覆盖 ${track.snapshots_scanned} 轮历史扫描`, `Across ${track.snapshots_scanned} scan snapshots`)}</div>
                  </div>
                  {(["1d", "3d", "7d"] as const).map((h) => {
                    const stat = track.horizons[h];
                    return (
                      <div key={h} className="kpi-card">
                        <div className="kpi-label">+{h} {t("胜率 / 平均收益", "WIN RATE / AVG RET")}</div>
                        <div className="kpi-value">
                          {stat.win_rate_pct !== null ? `${stat.win_rate_pct}%` : "-"}
                        </div>
                        <div className="kpi-sub mono">
                          {t("均值", "Avg")} {fmtPct(stat.avg_return_pct)} · {t("样本", "n=")} {stat.count}
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="card">
                  <div className="section-title">
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <Sparkles size={15} />
                      <TermTip termId="ross_veto" showIcon>
                        {t("近期无否决信号真实前瞻追踪", "Unvetoed Signal Forward Track Record")}
                      </TermTip>
                      {t("（点击币种进体检）", " (Click row for Coin Hub)")}
                    </span>
                  </div>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>{t("日期", "Date")}</th>
                          <th>{t("币种", "Coin")}</th>
                          <th>{t("档位", "Tier")}</th>
                          <th>{t("得分", "Score")}</th>
                          <th>{t("信号参考价", "Ref Price")}</th>
                          <th>{t("+1d 收益", "+1d Ret")}</th>
                          <th>{t("+3d 收益", "+3d Ret")}</th>
                          <th>{t("+7d 收益", "+7d Ret")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {track.recent.map((r) => (
                          <tr
                            key={`${r.stamp}-${r.symbol}`}
                            onClick={() => onOpenCoinHub(r.symbol)}
                          >
                            <td className="mono">{r.date}</td>
                            <td className="mono" style={{ fontWeight: 600 }}>
                              {r.symbol}
                            </td>
                            <td>
                              <span
                                className={
                                  r.tier === "强势候选" ? "badge badge-ok" : "badge badge-warn"
                                }
                              >
                                {localizeTier(locale, r.tier)}
                              </span>
                            </td>
                            <td className="mono">{r.score_text}</td>
                            <td className="mono">${fmtPrice(r.entry_price)}</td>
                            <td
                              className={`mono ${
                                (r.ret_1d_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                              }`}
                            >
                              {fmtPct(r.ret_1d_pct)}
                            </td>
                            <td
                              className={`mono ${
                                (r.ret_3d_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                              }`}
                            >
                              {fmtPct(r.ret_3d_pct)}
                            </td>
                            <td
                              className={`mono ${
                                (r.ret_7d_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                              }`}
                            >
                              {fmtPct(r.ret_7d_pct)}
                            </td>
                          </tr>
                        ))}
                        {track.recent.length === 0 && (
                          <tr>
                            <td colSpan={8} style={{ textAlign: "center", padding: 24, color: "var(--mute)" }}>
                              暂无可统计的历史快照信号
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            )
          )}
        </div>
      )}

      {/* Tab 2: Portfolio Correlation & Drawdown Checkup */}
      {tab === "checkup" && (
        <div>
          <div className="card" style={{ marginBottom: 16 }}>
            <div className="actions-row" style={{ gap: 10 }}>
              <input
                className="input mono"
                style={{ flex: 1, minWidth: 220 }}
                value={checkupInput}
                onChange={(e) => setCheckupInput(e.target.value)}
                placeholder={t("输入逗号分隔币种，如 BTCUSDT,ETHUSDT,SOLUSDT,SUIUSDT", "Comma-separated symbols, e.g. BTCUSDT,ETHUSDT,SOLUSDT,SUIUSDT")}
              />
              <select
                className="select"
                value={days}
                onChange={(e) => setDays(Number(e.target.value))}
              >
                <option value={30}>{t("近 30 天", "Last 30d")}</option>
                <option value={90}>{t("近 90 天", "Last 90d")}</option>
                <option value={180}>{t("近 180 天", "Last 180d")}</option>
              </select>
              {watchedSymbols.size >= 2 && (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    const list = Array.from(watchedSymbols).join(",");
                    setCheckupInput(list);
                    void runCheckup(list, days);
                  }}
                >
                  {t("使用我的自选", "Use Watchlist")} ({watchedSymbols.size})
                </button>
              )}
              <button
                type="button"
                className="btn btn-primary"
                disabled={checkupLoading}
                onClick={() => void runCheckup()}
              >
                {checkupLoading ? t("计算中...", "Computing...") : t("开始体检", "Run Checkup")}
              </button>
            </div>
          </div>

          {checkup && !checkup.available ? (
            <div className="banner banner-warn">
              {localizePortfolioReason(locale, checkup.reason) || t("暂无足够样本", "Insufficient overlap samples")}
              {checkup.missing_symbols.length > 0 && (
                <span className="mono">（{t("缺少日线：", "Missing: ")}{checkup.missing_symbols.join(", ")}）</span>
              )}
            </div>
          ) : (
            checkup && (
              <>
                <div className="kpi-grid">
                  <div className="kpi-card">
                    <div className="kpi-label">
                      <TermTip termId="r_multiple_corr">{t("平均两两相关性", "AVG PAIRWISE CORR.")}</TermTip>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <span className="kpi-value">{checkup.avg_correlation?.toFixed(3)}</span>
                      <span className={toneBadge(checkup.risk_tone)}>
                        {localizePortfolioRiskLabel(locale, checkup.risk_label)}
                      </span>
                    </div>
                    <div className="kpi-sub">{t(`重叠评估 ${checkup.days_evaluated} 个交易日`, `${checkup.days_evaluated} overlapping days`)}</div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">{t("等权组合区间收益", "EQUAL-WT RETURN")}</div>
                    <div className="kpi-value">
                      {fmtPct(checkup.portfolio_metrics?.total_return_pct)}
                    </div>
                    <div className="kpi-sub mono">
                      {t("BTC 基准", "BTC B&H")} {fmtPct(checkup.btc_metrics?.total_return_pct)}
                    </div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">{t("等权组合最大回撤", "EQUAL-WT MAXDD")}</div>
                    <div className="kpi-value text-neg">
                      -{checkup.portfolio_metrics?.max_drawdown_pct.toFixed(2)}%
                    </div>
                    <div className="kpi-sub mono">
                      {t("BTC 回撤", "BTC MaxDD")} -{checkup.btc_metrics?.max_drawdown_pct.toFixed(2)}%
                    </div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">{t("年化波动率 / Sharpe", "ANN. VOL / SHARPE")}</div>
                    <div className="kpi-value">
                      {checkup.portfolio_metrics?.ann_vol_pct.toFixed(1)}%
                    </div>
                    <div className="kpi-sub mono">
                      Sharpe {checkup.portfolio_metrics?.sharpe.toFixed(2)}
                    </div>
                  </div>
                </div>

                <div className="split-grid">
                  <div className="card">
                    <div className="section-title">{t("相关性热力矩阵 (Pearson)", "Correlation Matrix (Pearson)")}</div>
                    <div className="table-wrap">
                      <table className="corr-table mono">
                        <thead>
                          <tr>
                            <th />
                            {checkup.symbols.map((s) => (
                              <th key={s}>{s.replace("USDT", "")}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {checkup.symbols.map((rowSym, i) => (
                            <tr key={rowSym}>
                              <th>{rowSym.replace("USDT", "")}</th>
                              {checkup.matrix[i].map((val, j) => (
                                <td
                                  key={`${i}-${j}`}
                                  className="corr-cell"
                                  style={{ background: corrColor(val) }}
                                >
                                  {val.toFixed(2)}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <div className="card">
                    <div className="section-title">{t("等权自选组合 vs BTC 净值（起点 100）", "Equal-Weight Basket vs BTC (Base 100)")}</div>
                    <EquityChart
                      height={300}
                      series={[
                        {
                          name: t("自选等权", "Equal-Weight"),
                          color: "#137a4b",
                          data: checkup.curve.map((pt) => ({ time: pt.time, value: pt.portfolio })),
                          area: true,
                        },
                        {
                          name: t("BTC 基准", "BTC B&H"),
                          color: "#888888",
                          data: checkup.curve.map((pt) => ({ time: pt.time, value: pt.btc })),
                        },
                      ]}
                    />
                  </div>
                </div>
              </>
            )
          )}
        </div>
      )}

      {/* Tab 3: Alert & Daily Brief Subscriptions */}
      {tab === "alerts" && (
        <div className="split-grid">
          <form className="card" onSubmit={handleSaveAlert}>
            <div className="section-title">
              <span>{t("每日简报与异动推送配置", "Daily Brief & Alert Subscription")}</span>
              {publicMode && !user && (
                <button type="button" className="btn btn-sm btn-primary" onClick={onOpenAuth}>
                  <LogIn size={12} />
                  {t("登录保存订阅", "Sign In to Save")}
                </button>
              )}
            </div>

            {publicMode && !user && (
              <div className="banner banner-info">
                {t(
                  "无需登录即可预览简报格式；如需保存个人 Webhook 或 Telegram 推送并定时接收提醒，请先登录账号。",
                  "Preview brief format without signing in. Sign in to persist your personal Webhook or Telegram alerts.",
                )}
              </div>
            )}
            {alertError && <div className="banner banner-danger">{alertError}</div>}
            {alertNotice && <div className="banner banner-info">{alertNotice}</div>}

            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <input
                  type="checkbox"
                  checked={form.enabled}
                  onChange={(e) => setForm((f) => ({ ...f, enabled: e.target.checked }))}
                />
                <strong>{t("启用个人自动推送", "Enable Automated Alerts")}</strong>
              </label>

              <div>
                <div className="kpi-label">{t("推送通道", "DELIVERY CHANNEL")}</div>
                <div className="pill-tabs">
                  <button
                    type="button"
                    className={form.channel === "webhook" ? "pill-tab active" : "pill-tab"}
                    onClick={() => setForm((f) => ({ ...f, channel: "webhook" }))}
                  >
                    {t("飞书 / 企微 / Discord Webhook", "Feishu / WeCom / Discord Webhook")}
                  </button>
                  <button
                    type="button"
                    className={form.channel === "telegram" ? "pill-tab active" : "pill-tab"}
                    onClick={() => setForm((f) => ({ ...f, channel: "telegram" }))}
                  >
                    Telegram Bot
                  </button>
                </div>
              </div>

              {form.channel === "webhook" ? (
                <div>
                  <div className="kpi-label">Webhook URL</div>
                  <input
                    className="input"
                    style={{ width: "100%" }}
                    placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                    value={form.webhook_url}
                    onChange={(e) => setForm((f) => ({ ...f, webhook_url: e.target.value }))}
                  />
                </div>
              ) : (
                <div>
                  <div className="kpi-label">
                    Telegram Chat ID{" "}
                    {!alertMeta?.telegram_configured && (
                      <span className="text-muted">{t("（需服务端配置 BOT_TOKEN）", "(Requires server BOT_TOKEN)")}</span>
                    )}
                  </div>
                  <input
                    className="input mono"
                    style={{ width: "100%" }}
                    placeholder={t("例如 123456789", "e.g. 123456789")}
                    value={form.telegram_chat_id}
                    onChange={(e) =>
                      setForm((f) => ({ ...f, telegram_chat_id: e.target.value }))
                    }
                  />
                </div>
              )}

              <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 13 }}>
                <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={form.daily_brief}
                    onChange={(e) => setForm((f) => ({ ...f, daily_brief: e.target.checked }))}
                  />
                  {t("每日早报（市场方向仪 + 情绪 + 我的自选速览）", "Daily Brief (Regime Compass + F&G + Watchlist)")}
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={form.scanner_hit_alert}
                    onChange={(e) =>
                      setForm((f) => ({ ...f, scanner_hit_alert: e.target.checked }))
                    }
                  />
                  {t("自选币种进入动量扫描强势候选提醒", "Watchlist Strong Momentum Scan Alert")}
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={form.funding_extreme_alert}
                    onChange={(e) =>
                      setForm((f) => ({ ...f, funding_extreme_alert: e.target.checked }))
                    }
                  />
                  {t("资金费率极端拥挤告警", "Extreme Funding Crowding Alert")}
                </label>
              </div>

              <div className="actions-row">
                <button type="submit" className="btn btn-primary" disabled={alertBusy}>
                  {t("保存配置", "Save Settings")}
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={alertBusy}
                  onClick={() => void handleTestAlert()}
                >
                  <Send size={13} />
                  {t("发送测试消息", "Send Test")}
                </button>
              </div>
            </div>
          </form>

          <div className="card">
            <div className="section-title">{t("简报内容实时预览", "Live Brief Preview")}</div>
            <pre
              className="mono"
              style={{
                margin: 0,
                padding: 14,
                borderRadius: 6,
                background: "var(--canvas)",
                border: "1px solid var(--line)",
                whiteSpace: "pre-wrap",
                fontSize: 12.5,
                lineHeight: 1.6,
              }}
            >
              {alertMeta?.preview_text
                ? localizeAlertPreview(locale, alertMeta.preview_text)
                : t("正在生成简报预览...", "Generating preview...")}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
