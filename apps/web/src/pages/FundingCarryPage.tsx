import { CheckCircle2, FlaskConical, Play, RefreshCw, Star } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { EquityChart } from "../components/EquityChart";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import { localizeCarrySignal, localizeCongestion, localizeGate } from "../i18n/domainLabels";
import type {
  FundingOpportunitiesResponse,
  PortfolioBacktestResponse,
  StrategyValidationReport,
} from "../types";
import { fmtPct, fmtPrice } from "../utils/format";

interface FundingCarryPageProps {
  fundingVersion?: number;
  canSyncFunding?: boolean;
  watchedSymbols?: Set<string>;
  onToggleWatch?: (symbol: string) => void;
  onOpenCoinHub?: (symbol: string) => void;
}

export function FundingCarryPage({
  fundingVersion = 0,
  canSyncFunding = true,
  watchedSymbols = new Set<string>(),
  onToggleWatch,
  onOpenCoinHub,
}: FundingCarryPageProps) {
  const { locale, t } = useI18n();
  const [opps, setOpps] = useState<FundingOpportunitiesResponse | null>(null);
  const [validation, setValidation] = useState<StrategyValidationReport | null>(null);
  const [backtest, setBacktest] = useState<PortfolioBacktestResponse | null>(null);
  const [startDate, setStartDate] = useState("2020-01-01");
  const [syncing, setSyncing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [btLoading, setBtLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadAll() {
    setBusy(true);
    setBtLoading(true);
    try {
      const [oppRes, valRes] = await Promise.all([
        api.getFundingOpportunities(true),
        api.getFundingValidation(),
      ]);
      setOpps(oppRes);
      setValidation(valRes);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }

    try {
      const btRes = await api.runFundingBacktest({ start_date: startDate });
      setBacktest(btRes);
    } catch {
      // ignore non-blocking backtest failure
    } finally {
      setBtLoading(false);
    }
  }

  useEffect(() => {
    void loadAll();
  }, []);

  const prevFundingVersionRef = useRef(fundingVersion);
  useEffect(() => {
    if (fundingVersion > 0 && fundingVersion !== prevFundingVersionRef.current) {
      prevFundingVersionRef.current = fundingVersion;
      api
        .getFundingOpportunities(true)
        .then((oppRes) => setOpps(oppRes))
        .catch(() => {
          // keep current data on transient failure
        });
    }
  }, [fundingVersion]);

  async function handleSync() {
    setSyncing(true);
    setNotice(null);
    try {
      const res = await api.syncFunding();
      setNotice(`已同步 15 个主流永续资金费率（累计 ${res.total_records.toLocaleString()} 条结算记录）`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSyncing(false);
    }
  }

  async function handleBacktest() {
    setBusy(true);
    try {
      const btRes = await api.runFundingBacktest({ start_date: startDate });
      setBacktest(btRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const passed = Boolean(validation?.passed);

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="page-eyebrow">PROJECT · FUNDING RATE CARRY</div>
          <h1 className="page-title">{t("资金费率套利 & 拥挤度监控", "Funding Rate Carry & Crowding")}</h1>
          <p className="page-desc">
            {t(
              "1x Delta 中性（50% 现货多 + 50% 永续空）按 3d/7d 年化费率阈值进出，同步监控多空极度拥挤。",
              "1x Delta-neutral carry (50% spot long + 50% 1x perp short) governed by 3d/7d annualized funding thresholds.",
            )}
          </p>
        </div>

        <div className="actions-row">
          <label style={{ fontSize: 12, display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span>{t("回测起点", "Start")}</span>
            <input
              className="input mono"
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
            />
            <span style={{ color: "var(--muted)" }}>{t("至今", "to Present")}</span>
          </label>
          {canSyncFunding ? (
            <button className="btn" onClick={handleSync} disabled={syncing}>
              <RefreshCw size={14} />
              {syncing ? t("同步中...", "Syncing...") : t("同步最新费率", "Sync Rates")}
            </button>
          ) : (
            <span className="badge badge-blue">{t("后台定时同步", "Auto-synced")}</span>
          )}
          <button className="btn btn-primary" onClick={handleBacktest} disabled={busy}>
            <Play size={14} />
            {t("运行回测", "Run Backtest")}
          </button>
        </div>
      </div>

      {validation && (
        <div className={passed ? "banner banner-info" : "banner banner-warn"}>
          <div>
            <strong>
              {passed ? (
                <CheckCircle2 size={14} style={{ verticalAlign: "middle", marginRight: 6 }} />
              ) : (
                <FlaskConical size={14} style={{ verticalAlign: "middle", marginRight: 6 }} />
              )}
              {t("预注册检验结论：", "Validation Verdict: ")}
              {passed
                ? t("全部 5 条门限通过 (paper_ready)", "All 5 gates passed (paper_ready)")
                : t("未通过预注册门限 (research_failed)", "Pre-registered gates not met (research_failed)")}
            </strong>
            <div style={{ marginTop: 4, fontSize: 12.5 }}>
              {validation.benchmark_metrics &&
                t(
                  `策略 Sharpe ${validation.metrics.sharpe} / 回撤 ${validation.metrics.max_drawdown_pct}% vs 无条件全池 Carry ${validation.benchmark_metrics.sharpe} / 回撤 ${validation.benchmark_metrics.max_drawdown_pct}%`,
                  `Strategy Sharpe ${validation.metrics.sharpe} / MaxDD ${validation.metrics.max_drawdown_pct}% vs Always-On EW ${validation.benchmark_metrics.sharpe} / MaxDD ${validation.benchmark_metrics.max_drawdown_pct}%`,
                )}
            </div>
          </div>
          <span className={passed ? "badge badge-ok" : "badge badge-danger"}>
            {passed ? "PAPER READY" : "RESEARCH ONLY"}
          </span>
        </div>
      )}

      {error && <div className="banner banner-danger">{error}</div>}
      {notice && <div className="banner banner-info">{notice}</div>}

      {validation && (
        <div className="card" style={{ marginBottom: 16 }}>
          <div className="section-title">{t("预注册 5 条门限核查", "5 Pre-Registered Gate Checks")}</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 8 }}>
            {validation.gates.map((g) => {
              const lg = localizeGate(locale, g);
              return (
              <div
                key={g.name}
                style={{
                  padding: "8px 10px",
                  borderRadius: 6,
                  border: "1px solid var(--line)",
                  background: "var(--canvas)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                  <span style={{ fontSize: 12, fontWeight: 500 }}>{lg.name}</span>
                  <span className={g.passed ? "badge badge-ok" : "badge badge-danger"}>
                    {g.passed ? t("通过", "PASS") : t("未过", "FAIL")}
                  </span>
                </div>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--body)", marginTop: 4 }}>
                  {lg.detail}
                </div>
              </div>
              );
            })}
          </div>
        </div>
      )}

      {backtest && (
        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-label">
              <TermTip termId="sharpe_calmar">{t("净年化 CAGR", "NET CAGR")}</TermTip>
            </div>
            <div className="kpi-value text-pos">{fmtPct(backtest.metrics.cagr_pct)}</div>
            <div className="kpi-sub">{t("累计", "Total")} {fmtPct(backtest.metrics.total_return_pct)}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <TermTip termId="sharpe_calmar">{t("净 Sharpe / Calmar", "NET SHARPE / CALMAR")}</TermTip>
            </div>
            <div className="kpi-value">{backtest.metrics.sharpe.toFixed(3)}</div>
            <div className="kpi-sub">Calmar {backtest.metrics.calmar.toFixed(2)}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <TermTip termId="sharpe_calmar">{t("最大回撤", "MAX DRAWDOWN")}</TermTip>
            </div>
            <div className="kpi-value">{backtest.metrics.max_drawdown_pct.toFixed(2)}%</div>
            <div className="kpi-sub">{t("日胜率", "Daily Win")} {backtest.metrics.win_rate_pct.toFixed(1)}%</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">{t("开平次数 / 平均持仓数", "TRADES / AVG SLOTS")}</div>
            <div className="kpi-value">{backtest.trades_count ?? 0}</div>
            <div className="kpi-sub">{t("平均持有", "Avg")} {backtest.avg_positions ?? 0} {t("槽", "slots")}</div>
          </div>
        </div>
      )}

      <div className="split-grid">
        <div className="card">
          <div className="section-title">
            <span>{t("套利净值曲线（绿: 阈值策略 · 灰: 无条件全池 Carry）", "Carry Equity Curve (Green: Strategy · Gray: Always-On)")}</span>
            {btLoading && <span className="badge badge-blue">{t("回测计算中...", "Backtesting...")}</span>}
          </div>
          <EquityChart
            height={360}
            series={[
              { name: "Carry Strategy", color: "#137a4b", data: backtest?.equity_curve ?? [], area: true },
              { name: "Always-On EW", color: "#888888", data: backtest?.benchmark_curve ?? [] },
            ]}
          />
        </div>

        <div className="card">
          <div className="section-title">
            <span>
              <TermTip termId="delta_neutral_carry" showIcon>
                {t("15 永续资金费率与拥挤度监控", "15 Perp Funding & Crowding Monitor")}
              </TermTip>
            </span>
            <span className="badge badge-neutral">
              {opps?.live_premium ? t("实时费率 + 基差", "Live Rate + Basis") : t("缓存费率", "Cached")}
            </span>
          </div>
          <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("合约", "Contract")}</th>
                  <th>{t("标记价", "Mark")}</th>
                  <th><TermTip termId="funding_rate">{t("3d 年化", "3d Ann")}</TermTip></th>
                  <th><TermTip termId="funding_rate">{t("7d 年化", "7d Ann")}</TermTip></th>
                  <th><TermTip termId="basis_bps">{t("基差(bps)", "Basis(bps)")}</TermTip></th>
                  <th>{t("信号", "Signal")}</th>
                  <th>{t("拥挤度", "Crowding")}</th>
                </tr>
              </thead>
              <tbody>
                {(opps?.opportunities ?? []).map((o) => {
                  const watched = watchedSymbols.has(o.symbol);
                  return (
                  <tr
                    key={o.symbol}
                    onClick={() => onOpenCoinHub && onOpenCoinHub(o.symbol)}
                    title={onOpenCoinHub ? t(`查看 ${o.symbol} 全模块体检`, `Inspect ${o.symbol} Hub`) : undefined}
                  >
                    <td className="mono">
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                        {onToggleWatch && (
                          <button
                            type="button"
                            className={watched ? "star-btn active" : "star-btn"}
                            onClick={(e) => {
                              e.stopPropagation();
                              onToggleWatch(o.symbol);
                            }}
                            title={watched ? t("取消关注", "Remove") : t("加入关注", "Watch")}
                          >
                            <Star size={12} fill={watched ? "currentColor" : "none"} />
                          </button>
                        )}
                        {o.symbol}
                      </span>
                    </td>
                    <td className="num">{fmtPrice(o.mark_price)}</td>
                    <td className="num">{fmtPct(o.ann_3d_pct)}</td>
                    <td className="num" style={{ fontWeight: 600 }}>
                      {fmtPct(o.ann_7d_pct)}
                    </td>
                    <td className="num">{o.basis_bps !== null ? o.basis_bps.toFixed(1) : "-"}</td>
                    <td>
                      <span
                        className={
                          o.signal === "建仓"
                            ? "badge badge-ok"
                            : o.signal === "持有"
                              ? "badge badge-blue"
                              : "badge badge-neutral"
                        }
                      >
                        {localizeCarrySignal(locale, o.signal)}
                      </span>
                    </td>
                    <td>
                      <span
                        className={
                          o.crowding.includes("极度")
                            ? "badge badge-danger"
                            : o.crowding === "偏多正费率"
                              ? "badge badge-warn"
                              : "badge badge-neutral"
                        }
                      >
                        {localizeCongestion(locale, o.crowding)}
                      </span>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
