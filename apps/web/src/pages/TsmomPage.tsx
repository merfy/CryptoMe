import { CheckCircle2, FlaskConical, Play, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { EquityChart } from "../components/EquityChart";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import { localizeGate } from "../i18n/domainLabels";
import type {
  PortfolioBacktestResponse,
  StrategyValidationReport,
  TsmomSignalsResponse,
} from "../types";
import { fmtPct, fmtPrice, fmtUsd } from "../utils/format";

interface TsmomPageProps {
  onPaperUpdated: () => void;
  embedded?: boolean;
}

export function TsmomPage({ onPaperUpdated, embedded = false }: TsmomPageProps) {
  const { locale, t } = useI18n();
  const [signals, setSignals] = useState<TsmomSignalsResponse | null>(null);
  const [validation, setValidation] = useState<StrategyValidationReport | null>(null);
  const [backtest, setBacktest] = useState<PortfolioBacktestResponse | null>(null);
  const [targetVol, setTargetVol] = useState(0.25);
  const [startDate, setStartDate] = useState("2020-01-01");
  const [paperBudget, setPaperBudget] = useState(10000);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadAll() {
    setBusy(true);
    try {
      const [sigRes, valRes, btRes] = await Promise.all([
        api.getTsmomSignals(targetVol),
        api.getTsmomValidation(),
        api.runTsmomBacktest({ start_date: startDate, target_vol: targetVol }),
      ]);
      setSignals(sigRes);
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

  async function handleBacktest() {
    setBusy(true);
    try {
      const [sigRes, btRes] = await Promise.all([
        api.getTsmomSignals(targetVol),
        api.runTsmomBacktest({ start_date: startDate, target_vol: targetVol }),
      ]);
      setSignals(sigRes);
      setBacktest(btRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleSendPosition(symbol: string, weightPct: number, closePrice: number | null) {
    if (!closePrice || weightPct <= 0) return;
    const notional = Number(((paperBudget * weightPct) / 100).toFixed(2));
    if (notional <= 0) return;
    const res = await api.submitPaperOrder({
      symbol,
      notional_usd: notional,
      price: closePrice,
      source_project: "tsmom-ensemble",
      strategy_id: "tsmom_ensemble_v1",
      notes: `Target weight ${weightPct.toFixed(1)}%`,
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
              "固定 4 组几何 EMA 集成（8/24 · 16/48 · 32/96 · 64/192）+ 20 日波动率目标 + 动态 Top15 币池。",
              "4 geometric EMA pairs (8/24 · 16/48 · 32/96 · 64/192) + 20d volatility targeting + dynamic Top15 pool.",
            )}
          </div>
          <div className="actions-row">
            <label style={{ fontSize: 12 }}>
              <TermTip termId="tsmom_vol_target">{t("目标波动", "Target Vol")}</TermTip>
              <input
                className="input mono"
                style={{ width: 76, marginLeft: 6 }}
                type="number"
                step="0.05"
                value={targetVol}
                onChange={(e) => setTargetVol(Number(e.target.value) || 0.25)}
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
            <button className="btn btn-primary" onClick={handleBacktest} disabled={busy}>
              <Play size={14} />
              {busy ? t("计算中...", "Running...") : t("运行组合回测", "Run Backtest")}
            </button>
          </div>
        </div>
      ) : (
        <div className="page-header">
          <div>
            <div className="page-eyebrow">PROJECT · TSMOM ENSEMBLE</div>
            <h1 className="page-title">{t("多周期趋势集成", "TSMOM Ensemble")}</h1>
            <p className="page-desc">
              {t(
                "固定 4 组几何 EMA 集成（8/24 · 16/48 · 32/96 · 64/192）+ 20 日波动率目标 + 动态 Top15 币池。",
                "4 geometric EMA pairs (8/24 · 16/48 · 32/96 · 64/192) + 20d volatility targeting + dynamic Top15 pool.",
              )}
            </p>
          </div>

          <div className="actions-row">
            <label style={{ fontSize: 12 }}>
              <TermTip termId="tsmom_vol_target">{t("目标波动", "Target Vol")}</TermTip>
              <input
                className="input mono"
                style={{ width: 76, marginLeft: 6 }}
                type="number"
                step="0.05"
                value={targetVol}
                onChange={(e) => setTargetVol(Number(e.target.value) || 0.25)}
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
            <button className="btn btn-primary" onClick={handleBacktest} disabled={busy}>
              <Play size={14} />
              {busy ? t("计算中...", "Running...") : t("运行组合回测", "Run Backtest")}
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
                  `200 次循环随机择时对照：策略 Sharpe ${validation.metrics.sharpe} vs 对照均值 ${validation.control.mean_sharpe} (p = ${validation.control.p_value})`,
                  `200 circular random timing controls: Strategy Sharpe ${validation.metrics.sharpe} vs Control mean ${validation.control.mean_sharpe} (p = ${validation.control.p_value})`,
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
            <div className={`kpi-value ${backtest.metrics.cagr_pct >= 0 ? "text-pos" : "text-neg"}`}>
              {fmtPct(backtest.metrics.cagr_pct)}
            </div>
            <div className="kpi-sub">{t("累计", "Total")} {fmtPct(backtest.metrics.total_return_pct)}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <TermTip termId="sharpe_calmar">{t("净 Sharpe / Sortino", "NET SHARPE / SORTINO")}</TermTip>
            </div>
            <div className="kpi-value">{backtest.metrics.sharpe.toFixed(3)}</div>
            <div className="kpi-sub">Sortino {backtest.metrics.sortino.toFixed(2)}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <TermTip termId="sharpe_calmar">{t("最大回撤 / 波动率", "MAXDD / VOL")}</TermTip>
            </div>
            <div className="kpi-value text-neg">{backtest.metrics.max_drawdown_pct.toFixed(2)}%</div>
            <div className="kpi-sub">{t("年化波动", "Ann. Vol")} {backtest.metrics.ann_vol_pct.toFixed(1)}%</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">{t("日均换手 / 平均仓位", "TURNOVER / AVG POS")}</div>
            <div className="kpi-value">{backtest.avg_invested_pct?.toFixed(1) ?? "-"}%</div>
            <div className="kpi-sub">{t("日均换手", "Daily Turn.")} {backtest.avg_daily_turnover_pct?.toFixed(2) ?? "-"}%</div>
          </div>
        </div>
      )}

      <div className="split-grid">
        <div className="card">
          <div className="section-title">
            <span>{t("组合净值曲线（蓝: 策略 · 橙: BTC · 灰: 动态池等权）", "Portfolio Equity Curve (Blue: TSMOM · Orange: BTC · Gray: EW)")}</span>
          </div>
          <EquityChart
            height={360}
            series={[
              {
                name: "TSMOM",
                color: "#0070f3",
                data: backtest?.equity_curve ?? [],
                area: true,
              },
              {
                name: "BTC B&H",
                color: "#ab570a",
                data: backtest?.benchmarks?.btc ?? [],
              },
              {
                name: "EW B&H",
                color: "#888888",
                data: backtest?.benchmarks?.ew ?? [],
              },
            ]}
          />
        </div>

        <div className="card">
          <div className="section-title">
            <span>{t("当前截面目标权重", "Target Weights")} ({signals?.as_of_date ?? "-"})</span>
            <div className="actions-row">
              <span className="badge badge-blue">
                {t("总仓位", "Total")} {signals?.total_weight_pct ?? 0}%
              </span>
              <input
                className="input mono"
                style={{ width: 92, height: 28 }}
                type="number"
                value={paperBudget}
                onChange={(e) => setPaperBudget(Number(e.target.value) || 10000)}
                title={t("模拟盘总资金基数", "Paper portfolio base USD")}
              />
            </div>
          </div>
          <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("币种", "Coin")}</th>
                  <th>{t("收盘价", "Close")}</th>
                  <th>{t("多周期信号", "Signals")}</th>
                  <th>{t("波动率", "Vol")}</th>
                  <th>{t("目标权重", "Weight")}</th>
                  <th>{t("操作", "Action")}</th>
                </tr>
              </thead>
              <tbody>
                {(signals?.positions ?? []).map((p) => (
                  <tr key={p.symbol}>
                    <td className="mono">{p.symbol}</td>
                    <td className="num">{fmtPrice(p.close)}</td>
                    <td>
                      <div style={{ display: "flex", gap: 3 }}>
                        {Object.entries(p.horizons).map(([label, on]) => (
                          <span
                            key={label}
                            className={on ? "badge badge-ok" : "badge badge-neutral"}
                            style={{ fontSize: 10, padding: "1px 5px" }}
                            title={label}
                          >
                            {label}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="num">{p.ann_vol_pct.toFixed(1)}%</td>
                    <td className="num" style={{ fontWeight: 600 }}>
                      {p.target_weight_pct.toFixed(2)}%
                    </td>
                    <td>
                      <button
                        className="btn btn-sm"
                        disabled={p.target_weight_pct <= 0 || !p.close}
                        onClick={() => handleSendPosition(p.symbol, p.target_weight_pct, p.close)}
                        title={`按 ${fmtUsd((paperBudget * p.target_weight_pct) / 100)} 发送到模拟盘`}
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
