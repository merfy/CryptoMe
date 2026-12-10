import {
  ArrowLeft,
  BarChart3,
  ExternalLink,
  Flame,
  Newspaper,
  RefreshCw,
  Star,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { CandleChart } from "../components/CandleChart";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import {
  localizeCarrySignal,
  localizeNewsCategory,
  localizeOiQuadrant,
  localizeQuickCheckLabel,
  localizeScannerCondition,
  localizeTier,
  localizeTrendLabel,
} from "../i18n/domainLabels";
import type { CoinHubResponse, ToneKind } from "../types";
import { fmtPct, fmtPp, fmtPrice, fmtUsd } from "../utils/format";

interface CoinHubPageProps {
  symbol: string;
  watchedSymbols: Set<string>;
  onToggleWatch: (symbol: string) => void;
  onBackOverview: () => void;
  onJumpToTa: (symbol: string) => void;
  watchlistDataVersion?: number;
}

function toneBadge(tone: ToneKind | undefined): string {
  if (tone === "pos") return "badge badge-ok";
  if (tone === "neg") return "badge badge-danger";
  if (tone === "warn") return "badge badge-warn";
  return "badge badge-neutral";
}

export function CoinHubPage({
  symbol,
  watchedSymbols,
  onToggleWatch,
  onBackOverview,
  onJumpToTa,
  watchlistDataVersion = 0,
}: CoinHubPageProps) {
  const { locale, t, fmtTime } = useI18n();
  const [data, setData] = useState<CoinHubResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [derivLoading, setDerivLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [taMode, setTaMode] = useState<"donchian" | "price_action">("donchian");

  async function loadDerivatives(targetSym: string) {
    setDerivLoading(true);
    try {
      const d = await api.getCoinDerivatives(targetSym, true);
      setData((prev) => (prev && prev.meta.symbol === targetSym ? { ...prev, derivatives: d } : prev));
    } catch {
      // keep fast cached derivatives
    } finally {
      setDerivLoading(false);
    }
  }

  async function loadHub(silent = false) {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const res = await api.getCoinHub(symbol, true);
      setData(res);
      if (!silent) setLoading(false);
      if (res.derivatives.has_perp && !res.derivatives.live_ratios_loaded) {
        void loadDerivatives(res.meta.symbol);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载单币量化体检失败");
      if (!silent) setLoading(false);
    }
  }

  useEffect(() => {
    void loadHub(false);
  }, [symbol]);

  const prevVerRef = useRef(watchlistDataVersion);
  useEffect(() => {
    if (
      watchlistDataVersion > 0 &&
      watchlistDataVersion !== prevVerRef.current
    ) {
      prevVerRef.current = watchlistDataVersion;
      void loadHub(true);
    }
  }, [watchlistDataVersion, symbol]);

  const watched = watchedSymbols.has(symbol);
  const visibleNews = useMemo(
    () => (data?.news ?? []).filter((item) => (locale === "en" ? item.lang === "en" : true)),
    [data?.news, locale],
  );

  const activeOverlay =
    taMode === "donchian" ? data?.ta.donchian?.overlays : data?.ta.price_action?.overlays;

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="page-eyebrow">COIN QUANT HUB · MULTI-MODULE ANALYSIS</div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h1 className="page-title">{symbol} {t("全模块量化体检", "Quant Hub")}</h1>
            {data && (
              <span className={toneBadge(data.spot.trend_tone)}>
                {localizeTrendLabel(locale, data.spot.trend_label)}
              </span>
            )}
            {data?.meta.has_perp && <span className="badge badge-blue">{t("含永续合约", "Perp Active")}</span>}
          </div>
          <p className="page-desc">
            {t(
              "一站式汇总现货趋势、单币技术面叠加、强势币动量扫描体检、永续多空拥挤度与相关资讯。",
              "Spot trend, TA overlays, momentum scan diagnostics, perp positioning, and filtered coin news.",
            )}
          </p>
        </div>

        <div className="actions-row">
          <button className="btn" onClick={onBackOverview}>
            <ArrowLeft size={14} />
            {t("返回总览", "Overview")}
          </button>
          <button
            className={watched ? "btn btn-primary" : "btn"}
            onClick={() => onToggleWatch(symbol)}
          >
            <Star size={14} fill={watched ? "currentColor" : "none"} />
            {watched ? t("已关注", "Watched") : t("加入关注", "Watch")}
          </button>
          <button className="btn" onClick={() => onJumpToTa(symbol)}>
            {t("打开策略实验室", "Open Strategy Lab")}
          </button>
          <button className="btn" onClick={() => void loadHub(false)} disabled={loading}>
            <RefreshCw size={14} className={loading ? "spin" : ""} />
            {t("刷新", "Refresh")}
          </button>
        </div>
      </div>

      {error && <div className="banner banner-danger">{error}</div>}

      {data?.meta.queued_for_sync && (
        <div className="banner banner-info">
          <span>
            {t(
              "该币种日线 K 线已进入后台补齐队列，完成后页面将通过后台推送自动刷新完整技术指标。",
              "Daily candles queued for background ingestion; technical metrics will auto-refresh via SSE once synced.",
            )}
          </span>
        </div>
      )}

      {loading && !data ? (
        <div className="card" style={{ padding: 36, textAlign: "center", color: "var(--mute)" }}>
          {t(`正在聚合 ${symbol} 全模块量化数据...`, `Aggregating quantitative modules for ${symbol}...`)}
        </div>
      ) : (
        data && (
          <>
            {/* KPI Row */}
            <div className="kpi-grid">
              <div className="kpi-card">
                <div className="kpi-label">{t("现价 & 24h 涨跌", "PRICE & 24H")}</div>
                <div className="kpi-value">${fmtPrice(data.spot.price)}</div>
                <div
                  className={`kpi-sub mono ${
                    (data.spot.change_24h_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                  }`}
                >
                  24h {fmtPct(data.spot.change_24h_pct)} · 7d {fmtPct(data.spot.change_7d_pct)}
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">{t("相对 BTC 强弱", "RS VS BTC")}</div>
                <div className="kpi-value">{fmtPp(data.spot.vs_btc_7d_pp)}</div>
                <div className="kpi-sub mono">
                  30d vs BTC {fmtPp(data.spot.vs_btc_30d_pp)}
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">{t("均线偏离 (SMA50 / 200)", "MA BIAS (SMA50 / 200)")}</div>
                <div className="kpi-value">{fmtPct(data.spot.vs_sma50_pct)}</div>
                <div className="kpi-sub mono">
                  {t("偏离 SMA200", "vs SMA200")} {fmtPct(data.spot.vs_sma200_pct)}
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">
                  <TermTip termId="funding_rate">{t("8h 资金费率", "8h Funding")}</TermTip> /{" "}
                  <TermTip termId="basis_bps">{t("期现基差", "Basis")}</TermTip>
                </div>
                <div className="kpi-value">
                  {data.derivatives.funding_8h_pct !== null
                    ? fmtPct(data.derivatives.funding_8h_pct, 4)
                    : "-"}
                </div>
                <div className="kpi-sub mono">
                  {t("年化", "Ann.")} {fmtPct(data.derivatives.funding_ann_pct)} · {t("基差", "Basis")}{" "}
                  {data.derivatives.basis_bps !== null
                    ? `${data.derivatives.basis_bps.toFixed(1)}bps`
                    : "-"}
                </div>
              </div>
            </div>

            {/* Chart + TA */}
            <section className="card" style={{ marginBottom: 16 }}>
              <div className="section-title">
                <span>
                  {t(
                    `日线走势与策略叠加（1d · ${data.spot.candles.length} 根）`,
                    `Daily Chart & Strategy Overlay (1d · ${data.spot.candles.length} bars)`,
                  )}
                </span>
                {data.ta.available && (
                  <div className="pill-tabs">
                    <button
                      className={taMode === "donchian" ? "pill-tab active" : "pill-tab"}
                      onClick={() => setTaMode("donchian")}
                    >
                      Donchian v0.1
                    </button>
                    <button
                      className={taMode === "price_action" ? "pill-tab active" : "pill-tab"}
                      onClick={() => setTaMode("price_action")}
                    >
                      {t("价格行为 v0.2", "Price Action v0.2")}
                    </button>
                  </div>
                )}
              </div>

              {data.spot.candles.length > 0 ? (
                <CandleChart
                  candles={data.spot.candles}
                  lines={activeOverlay?.lines ?? []}
                  priceLines={activeOverlay?.price_lines ?? []}
                  height={360}
                />
              ) : (
                <div style={{ padding: 36, textAlign: "center", color: "var(--mute)" }}>
                  {t(
                    "暂无本地日线缓存，后台补齐后自动呈现图表。",
                    "No cached daily candles yet; chart will appear automatically after ingestion.",
                  )}
                </div>
              )}
            </section>

            {/* Diagnostics Grid */}
            <div className="coin-hub-grid" style={{ marginBottom: 16 }}>
              {/* Scanner Diagnostics */}
              <section className="card">
                <div className="section-title">
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                    <BarChart3 size={15} />
                    {t("强势币动量扫描体检", "Momentum Scan Diagnostics")}
                  </span>
                  {data.scanner.in_latest_candidates ? (
                    <span className="badge badge-ok">
                      {localizeTier(locale, data.scanner.tier)} · {data.scanner.score_text}
                    </span>
                  ) : (
                    <span className="badge badge-neutral">{t("未入 Top 候选池", "Not in Top Pool")}</span>
                  )}
                </div>

                {data.scanner.in_latest_candidates ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    <div className="check-list">
                      {(data.scanner.conditions ?? []).map((c) => {
                        const lc = localizeScannerCondition(locale, c);
                        return (
                        <div key={c.key} className="check-item">
                          <span>{lc.label}</span>
                          <span className={c.passed ? "badge badge-ok" : "badge badge-danger"}>
                            {c.passed ? t("通过", "PASS") : t("未过", "FAIL")} · {lc.threshold_text}
                          </span>
                        </div>
                        );
                      })}
                    </div>
                    <div className="check-list">
                      {(data.scanner.veto ?? []).map((v) => (
                        <div key={v.code} className="check-item">
                          <span className="mono" style={{ fontSize: 12 }}>{v.code}</span>
                          <span
                            className={
                              v.status === "triggered"
                                ? "badge badge-danger"
                                : v.status === "passed"
                                  ? "badge badge-ok"
                                  : "badge badge-neutral"
                            }
                          >
                            {v.status === "triggered"
                              ? t("否决", "VETO")
                              : v.status === "passed"
                                ? t("安全", "PASS")
                                : t("未知", "UNK")}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div className="check-list">
                    {(data.scanner.quick_checks ?? []).map((q) => (
                      <div key={q.label} className="check-item">
                        <span>{localizeQuickCheckLabel(locale, q.label)}</span>
                        <span className={q.passed ? "badge badge-ok" : "badge badge-neutral"}>
                          {q.passed ? "✓" : "✗"} {q.value_text}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Derivatives Diagnostics */}
              <section className="card">
                <div className="section-title">
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                    <Flame size={15} />
                    {t("衍生品与资金拥挤度", "Derivatives & Crowding")}
                  </span>
                  {derivLoading ? (
                    <span className="badge badge-blue">{t("加载实时多空/OI...", "Loading OI & L/S...")}</span>
                  ) : (() => {
                    const q = localizeOiQuadrant(locale, data.derivatives.oi_quadrant);
                    return (
                      <span className={toneBadge(q.tone)}>
                        {q.label}
                      </span>
                    );
                  })()}
                </div>

                {!data.derivatives.has_perp ? (
                  <div className="text-muted" style={{ padding: 16 }}>
                    {t(
                      "该币种当前无 Binance USDT 永续合约，仅展示现货与技术面维度。",
                      "No active Binance USDT perpetual contract for this pair; spot and TA views only.",
                    )}
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    <div className="check-list">
                      <div className="check-item">
                        <span><TermTip termId="open_interest">{t("未平仓合约量 (OI)", "Open Interest (OI)")}</TermTip></span>
                        <strong className="mono">
                          {fmtUsd(data.derivatives.oi_usd)} (
                          {fmtPct(data.derivatives.oi_change_24h_pct)})
                        </strong>
                      </div>
                      <div className="check-item">
                        <span><TermTip termId="long_short_ratio">{t("大户持仓多空比", "Top Trader L/S")}</TermTip></span>
                        <strong className="mono">
                          {data.derivatives.top_position_ratio?.toFixed(2) ?? "-"}（{t("多", "L")}{" "}
                          {data.derivatives.top_pos_long_pct?.toFixed(1) ?? "-"}%）
                        </strong>
                      </div>
                      <div className="check-item">
                        <span><TermTip termId="long_short_ratio">{t("全网账户多空比", "Global Accounts L/S")}</TermTip></span>
                        <strong className="mono">
                          {data.derivatives.global_account_ratio?.toFixed(2) ?? "-"}（{t("多", "L")}{" "}
                          {data.derivatives.global_long_account_pct?.toFixed(1) ?? "-"}%）
                        </strong>
                      </div>
                      <div className="check-item">
                        <span><TermTip termId="taker_ratio">{t("主动吃单买卖比", "Taker Buy/Sell Ratio")}</TermTip></span>
                        <strong className="mono">
                          {data.derivatives.taker_buy_sell_ratio?.toFixed(2) ?? "-"}（{t("买方", "Buy")}{" "}
                          {data.derivatives.taker_buy_pct?.toFixed(1) ?? "-"}%）
                        </strong>
                      </div>
                      {data.derivatives.carry_opportunity && (
                        <div className="check-item">
                          <span><TermTip termId="delta_neutral_carry">{t("1x 费率套利 7d 年化", "1x Carry 7d Ann.")}</TermTip></span>
                          <strong className="mono text-pos">
                            {fmtPct(data.derivatives.carry_opportunity.ann_7d_pct)} ·{" "}
                            {localizeCarrySignal(locale, data.derivatives.carry_opportunity.signal)}
                          </strong>
                        </div>
                      )}
                    </div>
                    <div className="text-muted" style={{ fontSize: 12 }}>
                      {localizeOiQuadrant(locale, data.derivatives.oi_quadrant).meaning}
                    </div>
                  </div>
                )}
              </section>
            </div>

            {/* Coin News */}
            <section className="card">
              <div className="section-title">
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <Newspaper size={15} />
                  {t(
                    `${data.meta.asset} 相关实时资讯（${visibleNews.length} 条）`,
                    `${data.meta.asset} Related News (${visibleNews.length})`,
                  )}
                </span>
                {locale === "en" && <span className="badge badge-blue mono">EN Feed Only</span>}
              </div>
              {visibleNews.length === 0 ? (
                <div className="text-muted" style={{ padding: 12, fontSize: 13 }}>
                  {t(
                    `近期缓存资讯中暂无直接提及 ${data.meta.asset} 的快讯。`,
                    `No recent cached English news mentioning ${data.meta.asset}.`,
                  )}
                </div>
              ) : (
                <div className="news-list" style={{ maxHeight: 360 }}>
                  {visibleNews.map((item) => (
                    <a
                      key={item.id}
                      href={item.url}
                      target="_blank"
                      rel="noreferrer"
                      className="news-item"
                    >
                      <div className="news-item-meta">
                        <span className="badge badge-neutral mono" style={{ fontSize: 10.5 }}>
                          {item.lang.toUpperCase()}
                        </span>
                        <span className="badge badge-blue" style={{ fontSize: 10.5 }}>
                          {localizeNewsCategory(locale, item.category, item.category_label)}
                        </span>
                        <span className="text-muted" style={{ fontSize: 11.5 }}>
                          {item.source} · {fmtTime(item.published_at)}
                        </span>
                      </div>
                      <div className="news-item-title">
                        <span>{item.title}</span>
                        <ExternalLink size={12} className="news-ext-icon" />
                      </div>
                    </a>
                  ))}
                </div>
              )}
            </section>
          </>
        )
      )}
    </div>
  );
}
