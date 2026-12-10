import { CheckCircle2, FlaskConical, Play, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { EquityChart } from "../components/EquityChart";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import { localizeGate, localizeXsBtcRegime } from "../i18n/domainLabels";
import type {
  PortfolioBacktestResponse,
  StrategyValidationReport,
  XsRankingsResponse,
} from "../types";
import { fmtPct, fmtPrice, fmtUsd } from "../utils/format";

interface XsMomentumPageProps {
  onPaperUpdated: () => void;
  embedded?: boolean;
}

export function XsMomentumPage({ onPaperUpdated, embedded = false }: XsMomentumPageProps) {
  const { locale, t } = useI18n();
  const [rankings, setRankings] = useState<XsRankingsResponse | null>(null);
  const [validation, setValidation] = useState<StrategyValidationReport | null>(null);
  const [backtest, setBacktest] = useState<PortfolioBacktestResponse | null>(null);
  const [rebalanceDays, setRebalanceDays] = useState(7);
  const [topK, setTopK] = useState(4);
  const [startDate, setStartDate] = useState("2020-01-01");
  const [paperBudget, setPaperBudget] = useState(10000);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadAll() {
    setBusy(true);
    try {
      const [rkRes, valRes, btRes] = await Promise.all([
        api.getXsRankings(),
        api.getXsValidation(),
        api.runXsBacktest({ start_date: startDate, rebalance_days: rebalanceDays, top_k: topK }),
      ]);
      setRankings(rkRes);
      setValidation(valRes);
      setBacktest(btRes);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void loadAll();
  }, []);

  async function handleRunBacktest() {
    setBusy(true);
    try {
      const btRes = await api.runXsBacktest({
        start_date: startDate,
        rebalance_days: rebalanceDays,
        top_k: topK,
      });
      setBacktest(btRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleSendOrder(symbol: string, weightPct: number, price: number | null) {
    if (!price || weightPct <= 0) return;
    const notional = Number(((paperBudget * weightPct) / 100).toFixed(2));
    const res = await api.submitPaperOrder({
      symbol,
      notional_usd: notional,
      price,
      source_project: "xs-momentum",
      strategy_id: "xs_momentum_v1",
      notes: `XS Top-${topK} weight ${weightPct.toFixed(1)}%`,
    });
    setNotice(`${symbol}: ${res.message}`);
    onPaperUpdated();
  }

  const passed = Boolean(validation?.passed);

  return (
    <div>
      {embedded ? (
        <div className="actions-row" style={{ marginBottom: 14, justifyContent: "space-between", flexWrap: "wrap" }}>
          <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
            {t(
              "每周对动态 Top20 成交额币池按 7d/14d/30d 风险调整动量排序，叠加 BTC 趋势闸门。",
              "Weekly Top20 volume pool ranked by 7d/14d/30d risk-adjusted momentum with BTC trend gate.",
            )}
          </div>
          <div className="actions-row">
            <label style={{ fontSize: 12 }}>
              {t("轮动周期(天)", "Rebal (d)")}
              <input
                className="input mono"
                style={{ width: 64, marginLeft: 6 }}
                type="number"
                value={rebalanceDays}
                onChange={(e) => setRebalanceDays(Number(e.target.value) || 7)}
              />
            </label>
            <label style={{ fontSize: 12 }}>
              Top K
              <input
                className="input mono"
                style={{ width: 58, marginLeft: 6 }}
                type="number"
                value={topK}
                onChange={(e) => setTopK(Number(e.target.value) || 4)}
              />
            </label>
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
            <button className="btn btn-primary" onClick={handleRunBacktest} disabled={busy}>
              <Play size={14} />
              {busy ? t("回测中...", "Running...") : t("运行回测", "Run Backtest")}
            </button>
          </div>
        </div>
      ) : (
        <div className="page-header">
          <div>
            <div className="page-eyebrow">PROJECT · CROSS-SECTIONAL MOMENTUM</div>
            <h1 className="page-title">
              <TermTip termId="xs_momentum" showIcon>{t("横截面动量轮动", "Cross-Sectional Momentum")}</TermTip>
            </h1>
            <p className="page-desc">
              {t(
                "每周对动态 Top20 成交额币池按 7d/14d/30d 风险调整动量排序，叠加 BTC 趋势闸门。",
                "Weekly Top20 volume pool ranked by 7d/14d/30d risk-adjusted momentum with BTC trend gate.",
              )}
            </p>
          </div>

          <div className="actions-row">
            <label style={{ fontSize: 12 }}>
              {t("轮动周期(天)", "Rebal (d)")}
              <input
                className="input mono"
                style={{ width: 64, marginLeft: 6 }}
                type="number"
                value={rebalanceDays}
                onChange={(e) => setRebalanceDays(Number(e.target.value) || 7)}
              />
            </label>
            <label style={{ fontSize: 12 }}>
              Top K
              <input
                className="input mono"
                style={{ width: 58, marginLeft: 6 }}
                type="number"
                value={topK}
                onChange={(e) => setTopK(Number(e.target.value) || 4)}
              />
            </label>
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
            <button className="btn btn-primary" onClick={handleRunBacktest} disabled={busy}>
              <Play size={14} />
              {busy ? t("回测中...", "Running...") : t("运行回测", "Run Backtest")}
            </button>
          </div>
        </div>
      )}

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
                ? t("全部门限通过 (paper_ready)", "All gates passed (paper_ready)")
                : t("未通过全部预注册门限 (research_failed)", "Gates not met (research_failed)")}
            </strong>
            <div style={{ marginTop: 4, fontSize: 12.5 }}>
              {validation.control &&
                t(
                  `同 BTC 闸门下 200 次随机选币对照：策略 Sharpe ${validation.metrics.sharpe} vs 对照均值 ${validation.control.mean_sharpe} (p = ${validation.control.p_value})`,
                  `200 random picks with same BTC gate: Strategy Sharpe ${validation.metrics.sharpe} vs Control mean ${validation.control.mean_sharpe} (p = ${validation.control.p_value})`,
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
            <div className="kpi-sub">{t("剔除最佳年", "Ex-Best Yr")} {fmtPct(backtest.metrics.cagr_ex_best_year_pct)}</div>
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
              <TermTip termId="sharpe_calmar">{t("最大回撤 / 年化波动", "MAXDD / VOL")}</TermTip>
            </div>
            <div className="kpi-value text-neg">{backtest.metrics.max_drawdown_pct.toFixed(2)}%</div>
            <div className="kpi-sub">{t("波动", "Vol")} {backtest.metrics.ann_vol_pct.toFixed(1)}%</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">{t("当前 BTC 闸门状态", "BTC REGIME GATE")}</div>
            <div className="kpi-value" style={{ fontSize: 17 }}>
              {localizeXsBtcRegime(locale, rankings?.btc_regime)}
            </div>
            <div className="kpi-sub">
              {t("周换手", "Weekly Turn.")} {backtest.avg_weekly_turnover_pct?.toFixed(1) ?? "-"}% · {t("平均仓位", "Avg Pos")} {backtest.avg_invested_pct?.toFixed(1) ?? "-"}%
            </div>
          </div>
        </div>
      )}

      <div className="split-grid">
        <div className="card">
          <div className="section-title">{t("组合净值曲线（蓝: 轮动策略 · 橙: BTC · 灰: 等权）", "Portfolio Equity Curve (Blue: XS · Orange: BTC · Gray: EW)")}</div>
          <EquityChart
            height={360}
            series={[
              { name: "XS Momentum", color: "#0070f3", data: backtest?.equity_curve ?? [], area: true },
              { name: "BTC B&H", color: "#ab570a", data: backtest?.benchmarks?.btc ?? [] },
              { name: "EW B&H", color: "#888888", data: backtest?.benchmarks?.ew ?? [] },
            ]}
          />
        </div>

        <div className="card">
          <div className="section-title">
            <span>{t("横截面排行榜", "Cross-Sectional Leaderboard")} ({rankings?.as_of_date ?? "-"})</span>
            <div className="actions-row">
              <span className="badge badge-blue">{t("仓位上限", "Cap")} {rankings?.btc_throttle_pct ?? 0}%</span>
              <input
                className="input mono"
                style={{ width: 92, height: 28 }}
                type="number"
                value={paperBudget}
                onChange={(e) => setPaperBudget(Number(e.target.value) || 10000)}
              />
            </div>
          </div>
          <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("币种", "Coin")}</th>
                  <th>{t("现价", "Price")}</th>
                  <th>7d / 14d / 30d</th>
                  <th>{t("动量分", "Score")}</th>
                  <th>{t("权重", "Wt")}</th>
                  <th>{t("操作", "Action")}</th>
                </tr>
              </thead>
              <tbody>
                {(rankings?.rankings ?? []).map((r) => (
                  <tr key={r.symbol} className={r.selected ? "selected" : ""}>
                    <td className="mono">{r.symbol}</td>
                    <td className="num">{fmtPrice(r.close)}</td>
                    <td className="num" style={{ fontSize: 12 }}>
                      {fmtPct(r.ret_7d_pct, 1)} / {fmtPct(r.ret_14d_pct, 1)} / {fmtPct(r.ret_30d_pct, 1)}
                    </td>
                    <td className="num">{r.score > -100 ? r.score.toFixed(2) : "-"}</td>
                    <td className="num" style={{ fontWeight: 600 }}>
                      {r.target_weight_pct > 0 ? `${r.target_weight_pct.toFixed(1)}%` : "-"}
                    </td>
                    <td>
                      <button
                        className="btn btn-sm"
                        disabled={!r.selected || !r.close}
                        onClick={() => handleSendOrder(r.symbol, r.target_weight_pct, r.close)}
                        title={`按 ${fmtUsd((paperBudget * r.target_weight_pct) / 100)} 发送模拟单`}
                      >
                        <Send size={12} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
