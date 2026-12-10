import {
  Activity,
  ArrowUpRight,
  BookOpen,
  Compass,
  ExternalLink,
  Flame,
  Newspaper,
  RefreshCw,
  Share2,
  Star,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { CoinSearchInput } from "../components/CoinSearchInput";
import { MiniPriceChart } from "../components/MiniPriceChart";
import { RegimeShareModal } from "../components/RegimeShareModal";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import {
  localizeAltSeasonLabel,
  localizeCarrySignal,
  localizeDivergence,
  localizeFngLabel,
  localizeNewsCategory,
  localizeOiQuadrant,
  localizeRegime,
  localizeTrendLabel,
} from "../i18n/domainLabels";
import type {
  AuthUser,
  NewsItem,
  OverviewResponse,
  ToneKind,
  WatchlistResponse,
} from "../types";
import { fmtPct, fmtPrice, fmtUsd } from "../utils/format";

interface OverviewPageProps {
  onNavigate: (route: string, options?: { strategy?: string; symbol?: string }) => void;
  onJumpToTa: (symbol: string) => void;
  overviewVersion?: number;
  newsVersion?: number;
  canForceRefresh?: boolean;
  liveConnected?: boolean;
  watchlist?: WatchlistResponse | null;
  watchedSymbols?: Set<string>;
  onToggleWatch?: (symbol: string) => void;
  onOpenCoinHub?: (symbol: string) => void;
  publicMode?: boolean;
  authUser?: AuthUser | null;
  onOpenAuth?: () => void;
}

const NEWS_CATEGORIES: { key: string; zh: string; en: string }[] = [
  { key: "all", zh: "全部分类", en: "All" },
  { key: "macro", zh: "宏观/联储", en: "Macro / Fed" },
  { key: "etf", zh: "ETF/机构", en: "ETF / Inst." },
  { key: "regulation", zh: "监管/政策", en: "Regulation" },
  { key: "security", zh: "安全", en: "Security" },
  { key: "exchange", zh: "交易所", en: "Exchange" },
  { key: "market", zh: "市场", en: "Market" },
];

function toneBadgeClass(tone: ToneKind | undefined): string {
  if (tone === "pos") return "badge badge-ok";
  if (tone === "neg") return "badge badge-danger";
  if (tone === "warn") return "badge badge-warn";
  return "badge badge-neutral";
}

function fngBarColor(val: number): string {
  if (val <= 20) return "#c50000";
  if (val <= 40) return "#ab570a";
  if (val < 60) return "#888888";
  if (val < 80) return "#137a4b";
  return "#0b6e41";
}

function fmtRelativeTime(tsSec: number, t: (zh: string, en: string) => string): string {
  const diff = Math.max(0, Math.floor(Date.now() / 1000) - tsSec);
  if (diff < 60) return t("刚刚", "Just now");
  if (diff < 3600) {
    const m = Math.floor(diff / 60);
    return t(`${m} 分钟前`, `${m}m ago`);
  }
  if (diff < 86400) {
    const h = Math.floor(diff / 3600);
    return t(`${h} 小时前`, `${h}h ago`);
  }
  const d = Math.floor(diff / 86400);
  return t(`${d} 天前`, `${d}d ago`);
}

export function OverviewPage({
  onNavigate,
  onJumpToTa,
  overviewVersion = 0,
  newsVersion = 0,
  canForceRefresh = true,
  liveConnected = false,
  watchlist = null,
  watchedSymbols = new Set<string>(),
  onToggleWatch,
  onOpenCoinHub,
  publicMode = false,
  authUser = null,
  onOpenAuth,
}: OverviewPageProps) {
  const { locale, t, fmtTime } = useI18n();
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [shareOpen, setShareOpen] = useState(false);
  const [degradedDismissed, setDegradedDismissed] = useState(false);
  const [welcomeDismissed, setWelcomeDismissed] = useState(() => {
    try {
      return window.localStorage.getItem("cryptome_guide_dismissed") === "1";
    } catch {
      return false;
    }
  });
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [derivSymbol, setDerivSymbol] = useState("BTCUSDT");

  const [newsItems, setNewsItems] = useState<NewsItem[]>([]);
  const [newsUpdatedAt, setNewsUpdatedAt] = useState<string | null>(null);
  const [newsSourcesInfo, setNewsSourcesInfo] = useState<{ ok: number; total: number }>({ ok: 0, total: 0 });
  const [newsLang, setNewsLang] = useState<"all" | "zh" | "en">("all");
  const [importantOnly, setImportantOnly] = useState(false);
  const [newsCategory, setNewsCategory] = useState("all");
  const [newsRefreshing, setNewsRefreshing] = useState(false);

  async function loadOverview(refresh = false) {
    if (refresh) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      const res = await api.getOverview({ refresh, live: true });
      setData(res);
      setNewsItems(res.news.items || []);
      setNewsUpdatedAt(res.news.updated_at);
      setNewsSourcesInfo({ ok: res.news.sources_ok, total: res.news.sources_total });
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载市场总览失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  async function refreshNewsOnly() {
    setNewsRefreshing(true);
    try {
      const res = await api.getOverviewNews({ refresh: true, limit: 60 });
      setNewsItems(res.items || []);
      setNewsUpdatedAt(res.updated_at);
      setNewsSourcesInfo({ ok: res.sources_ok, total: res.sources_total });
    } catch {
      // Keep current items on transient failure
    } finally {
      setNewsRefreshing(false);
    }
  }

  useEffect(() => {
    void loadOverview(false);
  }, []);

  const prevOverviewVersionRef = useRef(overviewVersion);
  useEffect(() => {
    if (overviewVersion > 0 && overviewVersion !== prevOverviewVersionRef.current) {
      prevOverviewVersionRef.current = overviewVersion;
      api
        .getOverview({ refresh: false, live: true })
        .then((res) => {
          setData(res);
          setNewsItems(res.news.items || []);
          setNewsUpdatedAt(res.news.updated_at);
          setNewsSourcesInfo({ ok: res.news.sources_ok, total: res.news.sources_total });
        })
        .catch(() => {
          // keep current screen on transient error
        });
    }
  }, [overviewVersion]);

  const prevNewsVersionRef = useRef(newsVersion);
  useEffect(() => {
    if (newsVersion > 0 && newsVersion !== prevNewsVersionRef.current) {
      prevNewsVersionRef.current = newsVersion;
      api
        .getOverviewNews({ refresh: false, limit: 60 })
        .then((res) => {
          setNewsItems(res.items || []);
          setNewsUpdatedAt(res.updated_at);
          setNewsSourcesInfo({ ok: res.sources_ok, total: res.sources_total });
        })
        .catch(() => {
          // keep current items on transient error
        });
    }
  }, [newsVersion]);

  const filteredNews = useMemo(() => {
    return newsItems.filter((item) => {
      if (locale === "en") {
        if (item.lang !== "en") return false;
      } else if (newsLang !== "all" && item.lang !== newsLang) {
        return false;
      }
      if (importantOnly && !item.important) return false;
      if (newsCategory !== "all" && item.category !== newsCategory) return false;
      return true;
    });
  }, [locale, newsItems, newsLang, importantOnly, newsCategory]);

  const newsPoolCount = useMemo(
    () => (locale === "en" ? newsItems.filter((i) => i.lang === "en").length : newsItems.length),
    [locale, newsItems],
  );

  const localRegime = useMemo(
    () => (data ? localizeRegime(locale, data.regime) : null),
    [data, locale],
  );

  const activeDeriv = useMemo(() => {
    if (!data?.derivatives?.length) return null;
    return (
      data.derivatives.find((d) => d.symbol === derivSymbol) || data.derivatives[0]
    );
  }, [data, derivSymbol]);

  const regimePct = data
    ? Math.max(
        4,
        Math.min(
          100,
          Math.round(((data.regime.score + data.regime.max_score) / (data.regime.max_score * 2)) * 100),
        ),
      )
    : 50;

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="page-eyebrow">MARKET COMPASS · CRYPTO OVERVIEW</div>
          <h1 className="page-title">{t("市场总览 · 交易方向参考", "Market Overview · Regime Compass")}</h1>
          <p className="page-desc">
            {t(
              "聚合主流币趋势、美盘溢价、衍生品多空博弈、稳定币活水与中英实时资讯，为日常交易定基调。",
              "Spot trends, Coinbase US premium, derivatives positioning, stablecoin liquidity, and real-time market news.",
            )}
          </p>
        </div>
        <div className="actions-row">
          <button
            className="btn btn-sm"
            onClick={() => onNavigate("/guide")}
            title={t("60 秒了解系统功能与指标解读", "Quick start & indicator guide")}
          >
            <BookOpen size={13} />
            {t("操作指南", "Guide")}
          </button>
          {liveConnected && (
            <span className="badge badge-ok">{t("自动同步中", "Live Sync")}</span>
          )}
          {data?.updated_at && (
            <span className="badge badge-neutral mono">
              {t("更新:", "Updated:")} {fmtTime(data.updated_at)}
            </span>
          )}
          {canForceRefresh && (
            <button
              className="btn btn-primary"
              onClick={() => void loadOverview(true)}
              disabled={loading || refreshing}
            >
              <RefreshCw size={14} className={refreshing ? "spin" : ""} />
              {refreshing ? t("刷新中...", "Refreshing...") : t("刷新数据", "Refresh")}
            </button>
          )}
        </div>
      </div>

      {!welcomeDismissed && (
        <div className="banner banner-info" style={{ alignItems: "center" }}>
          <span>
            {t(
              "初次使用 CryptoMe？花 60 秒看「操作指南」或「技术指南」，快速掌握综合方向仪、量化公式与免注册自选体检。",
              "New to CryptoMe? Spend 60s on the User Guide or Tech Glossary to explore the Regime Compass, formulas, and no-signup watchlist.",
            )}
          </span>
          <div className="actions-row">
            <button className="btn btn-sm btn-primary" onClick={() => onNavigate("/guide")}>
              {t("查看操作指南", "User Guide")}
            </button>
            <button className="btn btn-sm" onClick={() => onNavigate("/tech-guide")}>
              {t("技术指南", "Tech Glossary")}
            </button>
            <button
              className="btn btn-sm"
              onClick={() => {
                setWelcomeDismissed(true);
                try {
                  window.localStorage.setItem("cryptome_guide_dismissed", "1");
                } catch {
                  // ignore
                }
              }}
            >
              {t("知道了", "Got it")}
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="banner banner-danger">
          <span>{t("加载市场总览失败：", "Failed to load market overview: ")}{error}</span>
          <button className="btn btn-sm" onClick={() => void loadOverview(true)}>
            {t("重试", "Retry")}
          </button>
        </div>
      )}

      {(() => {
        if (!data || degradedDismissed || data.degraded_sources.length === 0) return null;
        const hasWorkingNews = newsSourcesInfo.ok > 0 || (data.news?.sources_ok ?? 0) > 0;
        const criticalDegraded = data.degraded_sources.filter(
          (src) => !(hasWorkingNews && src.startsWith("rss:")),
        );
        if (criticalDegraded.length === 0) return null;
        return (
          <div className="banner banner-warn">
            <span>
              {t(
                `部分核心数据源暂不可用（${criticalDegraded.join("、")}），其余模块正常展示。`,
                `Some core data feeds are temporarily degraded (${criticalDegraded.join(", ")}); other modules remain active.`,
              )}
            </span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setDegradedDismissed(true)}
              aria-label={t("关闭提示", "Dismiss")}
              title={t("关闭提示", "Dismiss")}
              style={{ padding: "0 6px" }}
            >
              <X size={13} />
            </button>
          </div>
        );
      })()}

      {loading && !data ? (
        <div className="card" style={{ padding: 36, textAlign: "center", color: "var(--mute)" }}>
          {t(
            "正在并发拉取现货行情、衍生品多空、宏观指数与中英资讯...",
            "Fetching spot prices, derivatives ratios, macro indices, and live feeds...",
          )}
        </div>
      ) : (
        data && (
          <>
            {/* Section 1: 综合方向仪 */}
            {localRegime && (
            <section className="card overview-compass" style={{ marginBottom: 16 }}>
              <div className="compass-top">
                <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <span className="compass-icon">
                    <Compass size={16} />
                  </span>
                  <span style={{ fontWeight: 600, fontSize: 15 }}>
                    <TermTip termId="regime_compass" showIcon>{t("综合方向仪", "Market Regime Compass")}</TermTip>
                  </span>
                  <span className={toneBadgeClass(localRegime.tone)} style={{ fontSize: 12.5 }}>
                    {localRegime.label}
                  </span>
                  <span className="mono text-muted" style={{ fontSize: 12 }}>
                    {t("得分", "Score")} {localRegime.score > 0 ? `+${localRegime.score}` : localRegime.score} /{" "}
                    {localRegime.max_score}
                  </span>
                </div>
                <div className="actions-row">
                  <button
                    className="btn btn-sm"
                    onClick={() => setShareOpen(true)}
                    title={t("生成今日市场方向长图或文字简报", "Generate PNG regime card or text brief")}
                  >
                    <Share2 size={13} />
                    {t("分享方向卡", "Share Card")}
                  </button>
                  {localRegime.action_hints.map((hint) => (
                    <button
                      key={hint.route}
                      className="btn btn-sm"
                      onClick={() => onNavigate(hint.route)}
                      title={hint.text}
                    >
                      {hint.route_label}
                      <ArrowUpRight size={13} />
                    </button>
                  ))}
                </div>
              </div>

              <div className="compass-bar-track">
                <div
                  className={`compass-bar-fill tone-${localRegime.tone}`}
                  style={{ width: `${regimePct}%` }}
                />
              </div>

              <p style={{ margin: "8px 0 12px", fontSize: 13.5, color: "var(--body)" }}>
                {localRegime.summary}
              </p>

              <div className="factor-grid">
                {localRegime.factors.map((f) => (
                  <div key={f.key} className="factor-chip">
                    <div className="factor-chip-head">
                      <span className="factor-name">{f.label}</span>
                      <span className={toneBadgeClass(f.tone)} style={{ fontSize: 11 }}>
                        {f.score > 0 ? `+${f.score}` : f.score}
                      </span>
                    </div>
                    <div className="factor-reading">{f.reading}</div>
                    <div className="factor-detail">{f.detail}</div>
                  </div>
                ))}
              </div>
            </section>
            )}

            {/* Section 2: BTC & ETH 迷你走势图双卡 */}
            <section className="mini-chart-grid" style={{ marginBottom: 16 }}>
              {data.mini_charts.map((mc) => {
                const pos24 = (mc.change_24h_pct ?? 0) >= 0;
                const cbBps = mc.coinbase_premium.premium_bps;
                return (
                  <div key={mc.symbol} className="card">
                    <div className="mini-card-head">
                      <div>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <span style={{ fontWeight: 600, fontSize: 16 }}>
                            {mc.asset} / USDT
                          </span>
                          <span className={toneBadgeClass(mc.trend_tone)}>
                            {localizeTrendLabel(locale, mc.trend_label)}
                          </span>
                          <span className="badge badge-neutral mono">{mc.interval}</span>
                        </div>
                        <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginTop: 4 }}>
                          <span className="kpi-value" style={{ fontSize: 22 }}>
                            ${fmtPrice(mc.price)}
                          </span>
                          <span className={`mono ${pos24 ? "text-pos" : "text-neg"}`} style={{ fontWeight: 600 }}>
                            {fmtPct(mc.change_24h_pct)}
                          </span>
                          <span className="mono text-muted" style={{ fontSize: 12 }}>
                            7d {fmtPct(mc.change_7d_pct)}
                          </span>
                        </div>
                      </div>
                      <button
                        className="btn btn-sm"
                        onClick={() => onJumpToTa(mc.symbol)}
                      >
                        {t("技术面 →", "TA Lab →")}
                      </button>
                    </div>

                    <div style={{ margin: "10px 0" }}>
                      <MiniPriceChart points={mc.points} positive={pos24} height={92} />
                    </div>

                    <div className="mini-card-meta mono">
                      <span>
                        <TermTip termId="coinbase_premium">{t("CB溢价", "CB Prem")}</TermTip>:{" "}
                        <strong
                          className={
                            cbBps === null
                              ? "text-muted"
                              : cbBps >= 5
                                ? "text-pos"
                                : cbBps <= -5
                                  ? "text-neg"
                                  : ""
                          }
                        >
                          {cbBps !== null ? `${cbBps > 0 ? "+" : ""}${cbBps.toFixed(1)} bps` : "-"}
                        </strong>
                      </span>
                      <span>
                        <TermTip termId="funding_rate">{t("8h费率", "8h Fund")}</TermTip>:{" "}
                        <strong>
                          {mc.funding_8h_pct !== null ? fmtPct(mc.funding_8h_pct, 4) : "-"}
                        </strong>
                      </span>
                      <span>
                        <TermTip termId="sma_ema">{t("偏离SMA50", "vs SMA50")}</TermTip>:{" "}
                        <strong
                          className={
                            mc.vs_sma50_pct === null
                              ? "text-muted"
                              : mc.vs_sma50_pct >= 0
                                ? "text-pos"
                                : "text-neg"
                          }
                        >
                          {mc.vs_sma50_pct !== null ? fmtPct(mc.vs_sma50_pct) : "-"}
                        </strong>
                      </span>
                    </div>
                  </div>
                );
              })}
            </section>

            {/* Section 3: 宏观与市场指数 KPI 网格 (6 cards) */}
            <section className="overview-kpi-grid" style={{ marginBottom: 16 }}>
              {/* Card 1: Fear & Greed */}
              <div className="kpi-card">
                <div className="kpi-label">
                  <TermTip termId="fear_greed">{t("恐惧与贪婪指数", "FEAR & GREED INDEX")}</TermTip>
                </div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                  <span className="kpi-value">
                    {data.macro.fear_greed.value ?? "-"}
                  </span>
                  <span
                    className={toneBadgeClass(
                      (data.macro.fear_greed.value ?? 50) <= 25
                        ? "neg"
                        : (data.macro.fear_greed.value ?? 50) >= 75
                          ? "warn"
                          : "neutral",
                    )}
                  >
                    {localizeFngLabel(locale, data.macro.fear_greed.value, data.macro.fear_greed.label_zh)}
                  </span>
                </div>
                <div className="fng-strip" title={t("近 30 日情绪变化", "30d sentiment history")}>
                  {(data.macro.fear_greed.history || []).map((pt) => (
                    <span
                      key={pt.timestamp}
                      className="fng-bar"
                      style={{
                        height: `${Math.max(15, pt.value)}%`,
                        background: fngBarColor(pt.value),
                      }}
                      title={`${pt.value} (${pt.classification})`}
                    />
                  ))}
                </div>
                <div className="kpi-sub mono">
                  {t("昨日", "Yest.")} {data.macro.fear_greed.yesterday ?? "-"} · {t("上周", "7d ago")}{" "}
                  {data.macro.fear_greed.last_week ?? "-"}
                </div>
              </div>

              {/* Card 2: Global Market Cap */}
              <div className="kpi-card">
                <div className="kpi-label">{t("全网总市值 & 24h 成交", "GLOBAL CAP & 24H VOL")}</div>
                <div className="kpi-value">
                  {fmtUsd(data.macro.global.total_market_cap_usd)}
                </div>
                <div className="kpi-sub mono">
                  <span
                    className={
                      (data.macro.global.market_cap_change_24h_pct ?? 0) >= 0
                        ? "text-pos"
                        : "text-neg"
                    }
                  >
                    24h {fmtPct(data.macro.global.market_cap_change_24h_pct)}
                  </span>
                  {" · "}Vol {fmtUsd(data.macro.global.total_volume_24h_usd)}
                </div>
              </div>

              {/* Card 3: Dominance */}
              <div className="kpi-card">
                <div className="kpi-label">
                  <TermTip termId="dominance_altseason">{t("市占率结构 (DOMINANCE)", "MARKET DOMINANCE")}</TermTip>
                </div>
                <div className="kpi-value">
                  BTC {data.macro.global.btc_dominance_pct !== undefined && data.macro.global.btc_dominance_pct !== null ? `${data.macro.global.btc_dominance_pct.toFixed(1)}%` : "-"}
                </div>
                <div className="kpi-sub mono">
                  ETH{" "}
                  {data.macro.global.eth_dominance_pct !== undefined && data.macro.global.eth_dominance_pct !== null
                    ? `${data.macro.global.eth_dominance_pct.toFixed(1)}%`
                    : "-"}{" "}
                  · USDT{" "}
                  {data.macro.global.usdt_dominance_pct !== undefined && data.macro.global.usdt_dominance_pct !== null
                    ? `${data.macro.global.usdt_dominance_pct.toFixed(1)}%`
                    : "-"}
                </div>
              </div>

              {/* Card 4: Stablecoins */}
              <div className="kpi-card">
                <div className="kpi-label">
                  <TermTip termId="stablecoin_flow">{t("稳定币总市值 & 净流入", "STABLECOIN CAP & FLOW")}</TermTip>
                </div>
                <div className="kpi-value">
                  {fmtUsd(data.macro.stablecoins.total_usd)}
                </div>
                <div className="kpi-sub mono">
                  7d{" "}
                  <span
                    className={
                      (data.macro.stablecoins.change_7d_pct ?? 0) >= 0
                        ? "text-pos"
                        : "text-neg"
                    }
                  >
                    {fmtPct(data.macro.stablecoins.change_7d_pct)} (
                    {fmtUsd(data.macro.stablecoins.change_7d_usd)})
                  </span>
                </div>
                <div className="kpi-sub mono" style={{ fontSize: 11 }}>
                  30d {fmtPct(data.macro.stablecoins.change_30d_pct)}
                </div>
              </div>

              {/* Card 5: Altcoin Season */}
              <div className="kpi-card">
                <div className="kpi-label">
                  <TermTip termId="dominance_altseason">{t("山寨季指数 (30d / 90d)", "ALTCOIN SEASON (30D/90D)")}</TermTip>
                </div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                  <span className="kpi-value">
                    {data.macro.altcoin_season.index_90d ?? data.macro.altcoin_season.index_30d ?? "-"}
                  </span>
                  <span className="badge badge-neutral">
                    {localizeAltSeasonLabel(
                      locale,
                      data.macro.altcoin_season.index_90d,
                      data.macro.altcoin_season.index_30d,
                      data.macro.altcoin_season.label_zh,
                    )}
                  </span>
                </div>
                <div className="alt-progress-track">
                  <div
                    className="alt-progress-fill"
                    style={{
                      width: `${Math.min(100, Math.max(0, data.macro.altcoin_season.index_90d ?? data.macro.altcoin_season.index_30d ?? 0))}%`,
                    }}
                  />
                </div>
                <div className="kpi-sub mono">
                  30d {data.macro.altcoin_season.index_30d ?? "-"} · {t("样本", "n=")}
                  {data.macro.altcoin_season.sample_size_30d}
                </div>
              </div>

              {/* Card 6: Breadth & Cross Ratios */}
              <div className="kpi-card">
                <div className="kpi-label">
                  <TermTip termId="market_breadth">{t("市场广度 & 汇率风向", "BREADTH & CROSS RATIOS")}</TermTip>
                </div>
                <div className="kpi-value">
                  {data.macro.breadth.adv_ratio_pct !== null &&
                  data.macro.breadth.adv_ratio_pct !== undefined
                    ? `${data.macro.breadth.adv_ratio_pct.toFixed(0)}% ${t("上涨", "Up")}`
                    : "-"}
                </div>
                <div className="kpi-sub mono">
                  &gt;5%: <span className="text-pos">{data.macro.breadth.strong_gainers_5pct ?? 0}</span>{" "}
                  / &lt;-5%: <span className="text-neg">{data.macro.breadth.sharp_losers_5pct ?? 0}</span>
                </div>
                <div className="kpi-sub mono" style={{ fontSize: 11 }}>
                  ETH/BTC {fmtPct(data.macro.cross_ratios.eth_btc?.change_24h_pct)} · SOL/BTC{" "}
                  {fmtPct(data.macro.cross_ratios.sol_btc?.change_24h_pct)}
                </div>
              </div>
            </section>

            {/* Section 4: Split Grid (Core Coins + Derivatives + Workbench | Real-time News) */}
            <div className="split-grid overview-split">
              {/* Left Column */}
              <div style={{ display: "flex", flexDirection: "column", gap: 16, minWidth: 0 }}>
                {/* My Watchlist & Search Card */}
                {onOpenCoinHub && onToggleWatch && (
                  <section className="card">
                    <div className="section-title">
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                        <Star size={15} className="text-pos" />
                        {t("我的关注自选", "My Watchlist")}
                        {watchlist?.is_default_preview && (
                          <span className="badge badge-neutral" style={{ fontSize: 10.5 }}>
                            {t("游客预览", "Guest Preview")}
                          </span>
                        )}
                      </span>
                      <span className="mono text-muted" style={{ fontSize: 11.5, fontWeight: 400 }}>
                        {watchlist && !watchlist.is_default_preview
                          ? `${watchlist.items.length} / ${watchlist.max_items}`
                          : t("点击币种进入全模块体检", "Click row for Coin Hub")}
                      </span>
                    </div>

                    <div style={{ marginBottom: 12 }}>
                      <CoinSearchInput
                        watchedSymbols={watchedSymbols}
                        onToggleWatch={onToggleWatch}
                        onOpenCoinHub={onOpenCoinHub}
                      />
                    </div>

                    {publicMode && !authUser && (
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: 8,
                          flexWrap: "wrap",
                          padding: "6px 10px",
                          marginBottom: 10,
                          borderRadius: 6,
                          background: "var(--canvas)",
                          border: "1px solid var(--line)",
                          fontSize: 12,
                          color: "var(--body)",
                        }}
                      >
                        <span>
                          {t(
                            "无需注册即可收藏币种（保存在本机浏览器）· 登录可跨设备同步",
                            "Save coins locally without signing up · Sign in to sync across devices",
                          )}
                        </span>
                        {onOpenAuth && (
                          <button type="button" className="btn btn-sm" onClick={onOpenAuth}>
                            {t("登录同步", "Sign In to Sync")}
                          </button>
                        )}
                      </div>
                    )}

                    {watchlist && watchlist.items.length > 0 ? (
                      <div className="table-wrap">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th>{t("币种", "Coin")}</th>
                              <th>{t("现价", "Price")}</th>
                              <th>24h</th>
                              <th>7d</th>
                              <th>{t("8h 费率", "8h Fund")}</th>
                              <th>{t("扫描器 / 趋势", "Scan / Trend")}</th>
                              <th style={{ textAlign: "right" }}>{t("操作", "Action")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {watchlist.items.map((w) => {
                              const isWatched = watchedSymbols.has(w.symbol);
                              return (
                                <tr
                                  key={w.symbol}
                                  onClick={() => onOpenCoinHub(w.symbol)}
                                  title={`打开 ${w.symbol} 全模块量化体检`}
                                >
                                  <td>
                                    <strong className="mono">{w.asset}</strong>
                                    <div className="mono text-muted" style={{ fontSize: 11 }}>
                                      {w.symbol}
                                    </div>
                                  </td>
                                  <td className="mono">${fmtPrice(w.price)}</td>
                                  <td
                                    className={`mono ${
                                      (w.change_24h_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                                    }`}
                                  >
                                    {fmtPct(w.change_24h_pct)}
                                  </td>
                                  <td
                                    className={`mono ${
                                      (w.change_7d_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                                    }`}
                                  >
                                    {fmtPct(w.change_7d_pct)}
                                  </td>
                                  <td className="mono">
                                    {w.funding_8h_pct !== null ? fmtPct(w.funding_8h_pct, 4) : "-"}
                                  </td>
                                  <td>
                                    <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                                      <span className={toneBadgeClass(w.trend_tone)}>
                                        {localizeTrendLabel(locale, w.trend_label)}
                                      </span>
                                      {w.scanner_hit && (
                                        <span className="badge badge-blue">
                                          {w.scanner_hit.score_text}
                                        </span>
                                      )}
                                    </div>
                                  </td>
                                  <td
                                    style={{ textAlign: "right" }}
                                    onClick={(e) => e.stopPropagation()}
                                  >
                                    <button
                                      type="button"
                                      className={isWatched ? "star-btn active" : "star-btn"}
                                      onClick={() => onToggleWatch(w.symbol)}
                                      title={isWatched ? "取消关注" : "加入关注"}
                                    >
                                      <Star size={14} fill={isWatched ? "currentColor" : "none"} />
                                    </button>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12.5, color: "var(--mute)" }}>
                        <span>{t("暂无关注币种，快速添加：", "No saved coins yet, quick add:")}</span>
                        {["BTCUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT"].map((s) => (
                          <button
                            key={s}
                            type="button"
                            className="btn btn-sm"
                            onClick={() => onToggleWatch(s)}
                          >
                            + {s.replace("USDT", "")}
                          </button>
                        ))}
                      </div>
                    )}
                  </section>
                )}

                {/* Core 5 Coins Table */}
                <section className="card">
                  <div className="section-title">
                    <span>{t("核心 5 币行情与杠杆结构", "Core 5 Coins & Leverage Structure")}</span>
                    <span className="text-muted mono" style={{ fontSize: 11.5, fontWeight: 400 }}>
                      {t("点击任意行进入全模块体检", "Click row for full diagnostics")}
                    </span>
                  </div>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>{t("币种", "Coin")}</th>
                          <th>{t("现价", "Price")}</th>
                          <th>24h</th>
                          <th>7d</th>
                          <th>{t("24h 成交额", "24h Vol")}</th>
                          <th><TermTip termId="open_interest">{t("持仓量 OI", "Open Int.")}</TermTip></th>
                          <th><TermTip termId="open_interest">{t("OI 量价四象限", "OI Quadrant")}</TermTip></th>
                          <th>
                            <TermTip termId="funding_rate">{t("8h 费率", "8h Fund")}</TermTip> /{" "}
                            <TermTip termId="basis_bps">{t("基差", "Basis")}</TermTip>
                          </th>
                          <th>{t("日线趋势", "Trend")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.core_coins.map((coin) => {
                          const isWatched = watchedSymbols.has(coin.symbol);
                          return (
                          <tr
                            key={coin.symbol}
                            onClick={() =>
                              onOpenCoinHub ? onOpenCoinHub(coin.symbol) : onJumpToTa(coin.symbol)
                            }
                            title={`点击查看 ${coin.symbol} 全模块体检`}
                          >
                            <td>
                              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                                {onToggleWatch && (
                                  <button
                                    type="button"
                                    className={isWatched ? "star-btn active" : "star-btn"}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onToggleWatch(coin.symbol);
                                    }}
                                    title={isWatched ? "取消关注" : "加入关注"}
                                  >
                                    <Star size={13} fill={isWatched ? "currentColor" : "none"} />
                                  </button>
                                )}
                                <div>
                                  <div style={{ fontWeight: 600 }}>{coin.asset}</div>
                                  <div className="mono text-muted" style={{ fontSize: 11 }}>
                                    {coin.name}
                                  </div>
                                </div>
                              </div>
                            </td>
                            <td className="mono">${fmtPrice(coin.price)}</td>
                            <td
                              className={`mono ${
                                (coin.change_24h_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                              }`}
                            >
                              {fmtPct(coin.change_24h_pct)}
                            </td>
                            <td
                              className={`mono ${
                                (coin.change_7d_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                              }`}
                            >
                              {fmtPct(coin.change_7d_pct)}
                            </td>
                            <td className="mono">{fmtUsd(coin.quote_volume_24h_usd)}</td>
                            <td className="mono">
                              <div>{fmtUsd(coin.oi_usd)}</div>
                              <div
                                style={{ fontSize: 11 }}
                                className={
                                  (coin.oi_change_24h_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                                }
                              >
                                {fmtPct(coin.oi_change_24h_pct)}
                              </div>
                            </td>
                            <td>
                              {(() => {
                                const q = localizeOiQuadrant(locale, coin.oi_quadrant);
                                return (
                                  <span className={toneBadgeClass(q.tone)} title={q.meaning}>
                                    {q.label}
                                  </span>
                                );
                              })()}
                            </td>
                            <td className="mono">
                              <div>
                                {coin.funding_8h_pct !== null ? fmtPct(coin.funding_8h_pct, 4) : "-"}
                              </div>
                              <div className="text-muted" style={{ fontSize: 11 }}>
                                {coin.basis_bps !== null ? `${coin.basis_bps > 0 ? "+" : ""}${coin.basis_bps.toFixed(1)} bps` : "-"}
                              </div>
                            </td>
                            <td>
                              <span className={toneBadgeClass(coin.trend_tone)}>
                                {localizeTrendLabel(locale, coin.trend_label)}
                              </span>
                            </td>
                          </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>

                {/* Derivatives Long/Short Positioning */}
                <section className="card">
                  <div className="section-title">
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <Flame size={15} />
                      {t("衍生品多空博弈（Binance USDⓈ-M）", "Derivatives Positioning (Binance USDⓈ-M)")}
                    </span>
                    <div className="pill-tabs">
                      {data.derivatives.map((d) => (
                        <button
                          key={d.symbol}
                          className={derivSymbol === d.symbol ? "pill-tab active" : "pill-tab"}
                          onClick={() => setDerivSymbol(d.symbol)}
                        >
                          {d.asset}
                        </button>
                      ))}
                    </div>
                  </div>

                  {activeDeriv && (() => {
                    const localDiv = localizeDivergence(locale, activeDeriv.divergence);
                    const localQuad = localizeOiQuadrant(locale, activeDeriv.oi_quadrant);
                    return (
                    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                      <div className="deriv-summary-row">
                        <span className={toneBadgeClass(localDiv.tone)}>
                          {localDiv.label}
                        </span>
                        <span style={{ fontSize: 13, color: "var(--body)" }}>
                          {localDiv.summary}
                        </span>
                      </div>

                      <div className="deriv-bars-grid">
                        {/* Top Trader Position L/S */}
                        <div className="deriv-box">
                          <div className="deriv-box-head">
                            <span><TermTip termId="long_short_ratio">{t("大户持仓多空比（按仓位）", "Top Trader L/S (Position)")}</TermTip></span>
                            <strong className="mono">
                              {activeDeriv.top_position_ratio?.toFixed(2) ?? "-"}
                            </strong>
                          </div>
                          <div className="ratio-bar">
                            <div
                              className="ratio-long"
                              style={{ width: `${activeDeriv.top_pos_long_pct ?? 50}%` }}
                            />
                            <div
                              className="ratio-short"
                              style={{ width: `${activeDeriv.top_pos_short_pct ?? 50}%` }}
                            />
                          </div>
                          <div className="deriv-box-foot mono">
                            <span className="text-pos">
                              {t("多", "L")} {activeDeriv.top_pos_long_pct?.toFixed(1) ?? "-"}%
                            </span>
                            <span className="text-neg">
                              {t("空", "S")} {activeDeriv.top_pos_short_pct?.toFixed(1) ?? "-"}%
                            </span>
                          </div>
                        </div>

                        {/* Global Account L/S */}
                        <div className="deriv-box">
                          <div className="deriv-box-head">
                            <span><TermTip termId="long_short_ratio">{t("全网账户多空比（按人数）", "Global Accounts L/S")}</TermTip></span>
                            <strong className="mono">
                              {activeDeriv.global_account_ratio?.toFixed(2) ?? "-"}
                            </strong>
                          </div>
                          <div className="ratio-bar">
                            <div
                              className="ratio-long"
                              style={{ width: `${activeDeriv.global_long_account_pct ?? 50}%` }}
                            />
                            <div
                              className="ratio-short"
                              style={{ width: `${activeDeriv.global_short_account_pct ?? 50}%` }}
                            />
                          </div>
                          <div className="deriv-box-foot mono">
                            <span className="text-pos">
                              {t("多", "L")} {activeDeriv.global_long_account_pct?.toFixed(1) ?? "-"}%
                            </span>
                            <span className="text-neg">
                              {t("空", "S")} {activeDeriv.global_short_account_pct?.toFixed(1) ?? "-"}%
                            </span>
                          </div>
                        </div>

                        {/* Taker Buy/Sell */}
                        <div className="deriv-box">
                          <div className="deriv-box-head">
                            <span><TermTip termId="taker_ratio">{t("主动吃单买卖比（Taker）", "Taker Buy/Sell Ratio")}</TermTip></span>
                            <strong className="mono">
                              {activeDeriv.taker_buy_sell_ratio?.toFixed(2) ?? "-"}
                            </strong>
                          </div>
                          <div className="ratio-bar">
                            <div
                              className="ratio-long"
                              style={{ width: `${activeDeriv.taker_buy_pct ?? 50}%` }}
                            />
                            <div
                              className="ratio-short"
                              style={{
                                width: `${
                                  activeDeriv.taker_buy_pct !== null &&
                                  activeDeriv.taker_buy_pct !== undefined
                                    ? 100 - activeDeriv.taker_buy_pct
                                    : 50
                                }%`,
                              }}
                            />
                          </div>
                          <div className="deriv-box-foot mono">
                            <span className="text-pos">
                              {t("买方主动", "Taker Buy")} {activeDeriv.taker_buy_pct?.toFixed(1) ?? "-"}%
                            </span>
                            <span className="text-neg">
                              {t("卖方主动", "Taker Sell")}{" "}
                              {activeDeriv.taker_buy_pct !== null &&
                              activeDeriv.taker_buy_pct !== undefined
                                ? (100 - activeDeriv.taker_buy_pct).toFixed(1)
                                : "-"}
                              %
                            </span>
                          </div>
                        </div>
                      </div>

                      <div className="deriv-footnote">
                        <span className={toneBadgeClass(localQuad.tone)}>
                          {localQuad.label}
                        </span>
                        <span className="text-muted" style={{ fontSize: 12.5 }}>
                          {localQuad.meaning}
                        </span>
                      </div>
                    </div>
                    );
                  })()}
                </section>

                {/* CryptoMe Workbench Quick Strip */}
                <section className="card">
                  <div className="section-title">
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <Activity size={15} />
                      {t("CryptoMe 工作台联动速览", "CryptoMe Workbench Snapshot")}
                    </span>
                    <button
                      className="btn btn-sm"
                      onClick={() => onNavigate("/insights")}
                    >
                      {t("信号胜率 & 组合体检 →", "Track Record & Checkup →")}
                    </button>
                  </div>
                  <div className="workbench-strip">
                    <div className="workbench-tile">
                      <div className="workbench-tile-head">
                        <span className="kpi-label" style={{ marginBottom: 0 }}>
                          {t("强势币动量扫描", "Strong Momentum Scan")}
                        </span>
                        <button
                          className="btn btn-sm"
                          onClick={() => onNavigate("/scanner")}
                        >
                          {t("进入", "Open")}
                        </button>
                      </div>
                      {data.workbench.scanner.available ? (
                        <>
                          <div className="mono" style={{ fontWeight: 600, fontSize: 14 }}>
                            Strong {data.workbench.scanner.strong_count} · Watch{" "}
                            {data.workbench.scanner.watch_count}
                          </div>
                          <div className="text-muted" style={{ fontSize: 12 }}>
                            {data.workbench.scanner.top_candidates.length > 0
                              ? data.workbench.scanner.top_candidates
                                  .map((c) => `${c.symbol.replace("USDT", "")} (${fmtPct(c.change_24h_pct)})`)
                                  .join(" · ")
                              : t("暂无候选", "No candidates")}
                          </div>
                        </>
                      ) : (
                        <div className="text-muted" style={{ fontSize: 12 }}>
                          {t("暂无本地扫描快照", "No local scan snapshot")}
                        </div>
                      )}
                    </div>

                    <div className="workbench-tile">
                      <div className="workbench-tile-head">
                        <span className="kpi-label" style={{ marginBottom: 0 }}>
                          {t("资金费率套利", "Funding Carry")}
                        </span>
                        <button
                          className="btn btn-sm"
                          onClick={() => onNavigate("/funding-carry")}
                        >
                          {t("进入", "Open")}
                        </button>
                      </div>
                      {data.workbench.funding_carry.available ? (
                        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                          {data.workbench.funding_carry.top_opportunities.map((opp) => (
                            <div key={opp.symbol} className="mono" style={{ fontSize: 12.5 }}>
                              <strong>{opp.symbol.replace("USDT", "")}</strong> {t("7d年化", "7d Ann.")}{" "}
                              <span className="text-pos">{fmtPct(opp.ann_7d_pct)}</span> ·{" "}
                              {localizeCarrySignal(locale, opp.signal)}
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="text-muted" style={{ fontSize: 12 }}>
                          {t("暂无本地费率缓存", "No local funding cache")}
                        </div>
                      )}
                    </div>

                    <div className="workbench-tile">
                      <div className="workbench-tile-head">
                        <span className="kpi-label" style={{ marginBottom: 0 }}>
                          {t("模拟盘 & 风控", "Paper & Risk")}
                        </span>
                        <button
                          className="btn btn-sm"
                          onClick={() => onNavigate("/paper")}
                        >
                          {t("进入", "Open")}
                        </button>
                      </div>
                      {data.workbench.paper ? (
                        <>
                          <div className="mono" style={{ fontWeight: 600, fontSize: 14 }}>
                            {fmtUsd(data.workbench.paper.equity_usd)} ·{" "}
                            {data.workbench.paper.open_positions_count} {t("仓", "pos")}
                          </div>
                          <div className="mono text-muted" style={{ fontSize: 12 }}>
                            {t("浮盈", "uPnL")} {fmtUsd(data.workbench.paper.unrealized_pnl_usd)} ·{" "}
                            {data.workbench.paper.stopped
                              ? t("已熔断 STOP", "STOPPED")
                              : t("运行正常", "Active")}
                          </div>
                        </>
                      ) : (
                        <div className="text-muted" style={{ fontSize: 12 }}>
                          {t("模拟盘状态暂不可用", "Paper status unavailable")}
                        </div>
                      )}
                    </div>
                  </div>
                </section>
              </div>

              {/* Right Column: Bilingual News Feed (Strict English in EN mode) */}
              <section className="card news-panel">
                <div className="section-title">
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                    <Newspaper size={15} />
                    {t("实时重要消息（中英聚合）", "Real-Time Market News")}
                  </span>
                  <div className="actions-row">
                    <span className="mono text-muted" style={{ fontSize: 11 }}>
                      {t("源", "Src")} {newsSourcesInfo.ok}/{newsSourcesInfo.total}
                    </span>
                    {canForceRefresh && (
                      <button
                        className="btn btn-sm"
                        onClick={() => void refreshNewsOnly()}
                        disabled={newsRefreshing}
                        title={t("仅刷新资讯", "Refresh news")}
                      >
                        <RefreshCw size={12} className={newsRefreshing ? "spin" : ""} />
                        {t("刷新", "Refresh")}
                      </button>
                    )}
                  </div>
                </div>

                <div className="news-toolbar">
                  {locale === "en" ? (
                    <span className="badge badge-blue mono">EN Feed Only</span>
                  ) : (
                    <div className="pill-tabs">
                      {(
                        [
                          { key: "all", label: t("全部", "All") },
                          { key: "zh", label: t("中文", "ZH") },
                          { key: "en", label: "EN" },
                        ] as const
                      ).map((opt) => (
                        <button
                          key={opt.key}
                          className={newsLang === opt.key ? "pill-tab active" : "pill-tab"}
                          onClick={() => setNewsLang(opt.key)}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  )}

                  <button
                    className={importantOnly ? "btn btn-sm btn-primary" : "btn btn-sm"}
                    onClick={() => setImportantOnly((v) => !v)}
                  >
                    {t("仅高重要度", "Important Only")}
                  </button>
                </div>

                <div className="news-cats">
                  {NEWS_CATEGORIES.map((cat) => (
                    <button
                      key={cat.key}
                      className={
                        newsCategory === cat.key ? "cat-pill active" : "cat-pill"
                      }
                      onClick={() => setNewsCategory(cat.key)}
                    >
                      {t(cat.zh, cat.en)}
                    </button>
                  ))}
                </div>

                <div className="news-list">
                  {filteredNews.length === 0 ? (
                    <div style={{ padding: 24, textAlign: "center", color: "var(--mute)" }}>
                      {t(
                        "当前筛选条件下暂无资讯，可放宽过滤或点击右上角刷新。",
                        "No matching news under current filters.",
                      )}
                    </div>
                  ) : (
                    filteredNews.map((item) => (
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
                          {item.important && (
                            <span className="badge badge-danger" style={{ fontSize: 10.5 }}>
                              {t("重要", "Key")}
                            </span>
                          )}
                          <span className="badge badge-blue" style={{ fontSize: 10.5 }}>
                            {localizeNewsCategory(locale, item.category, item.category_label)}
                          </span>
                          <span className="text-muted" style={{ fontSize: 11.5 }}>
                            {item.source}
                          </span>
                          <span
                            className="mono text-muted"
                            style={{ fontSize: 11, marginLeft: "auto" }}
                          >
                            {fmtRelativeTime(item.published_ts, t)}
                          </span>
                        </div>
                        <div className="news-item-title">
                          <span>{item.title}</span>
                          <ExternalLink size={12} className="news-ext-icon" />
                        </div>
                        {item.summary && (
                          <div className="news-item-summary">{item.summary}</div>
                        )}
                      </a>
                    ))
                  )}
                </div>

                {newsUpdatedAt && (
                  <div className="mono text-muted" style={{ fontSize: 11, marginTop: 10 }}>
                    {t("资讯更新时间：", "News updated:")} {fmtTime(newsUpdatedAt)} · {t("显示", "Showing")}{" "}
                    {filteredNews.length} / {newsPoolCount}
                  </div>
                )}
              </section>
            </div>
            <RegimeShareModal
              open={shareOpen}
              onClose={() => setShareOpen(false)}
              data={data}
            />
          </>
        )
      )}
    </div>
  );
}
