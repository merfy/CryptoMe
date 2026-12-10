import { FlaskConical, Play } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { CandleChart } from "../components/CandleChart";
import { SymbolPicker } from "../components/SymbolPicker";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import {
  localizeBinding,
  localizeGate,
  localizeStrategyName,
  localizeStrategySummary,
  localizeTaNote,
  localizeTaRegimeState,
} from "../i18n/domainLabels";
import type {
  CandlePoint,
  ReplayResponse,
  StrategyMeta,
  TaAnalysisResult,
} from "../types";
import { fmtPct, fmtPrice, fmtUsd } from "../utils/format";

interface SingleCoinTaPageProps {
  initialSymbol?: string | null;
  initialStrategy?: string | null;
  onSymbolChange?: (symbol: string) => void;
  embedded?: boolean;
}

export function SingleCoinTaPage({
  initialSymbol,
  initialStrategy,
  onSymbolChange,
  embedded = false,
}: SingleCoinTaPageProps) {
  const { locale, t } = useI18n();
  const [strategies, setStrategies] = useState<StrategyMeta[]>([]);
  const [researchNote, setResearchNote] = useState("");
  const [symbols, setSymbols] = useState<string[]>([]);
  const [selectedStrategy, setSelectedStrategy] = useState(initialStrategy || "donchian_v01");
  const [selectedSymbol, setSelectedSymbol] = useState(initialSymbol || "BTCUSDT");

  const [candles, setCandles] = useState<CandlePoint[]>([]);
  const [analysis, setAnalysis] = useState<TaAnalysisResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [replayStart, setReplayStart] = useState("2022-01-01");
  const [replayScope, setReplayScope] = useState<"single" | "pool">("single");
  const [replayResult, setReplayResult] = useState<ReplayResponse | null>(null);
  const [replayLoading, setReplayLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialSymbol) {
      setSelectedSymbol(initialSymbol);
      setReplayResult(null);
    }
  }, [initialSymbol]);

  useEffect(() => {
    if (initialStrategy) {
      setSelectedStrategy(initialStrategy);
      setReplayResult(null);
    }
  }, [initialStrategy]);

  useEffect(() => {
    Promise.all([api.getTaStrategies(), api.getTaSymbols()])
      .then(([stratRes, symRes]) => {
        setStrategies(stratRes.items);
        setResearchNote(stratRes.research_note);
        setSymbols(symRes.symbols);
        setSelectedSymbol((prev) => {
          if (prev) return prev;
          return symRes.symbols.includes("BTCUSDT")
            ? "BTCUSDT"
            : symRes.symbols[0] || "BTCUSDT";
        });
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  useEffect(() => {
    if (!selectedSymbol) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([
      api.getKlines(selectedSymbol, "1d", 240, true),
      api.analyzeTa(selectedSymbol, selectedStrategy, 240, true),
    ])
      .then(([kRes, aRes]) => {
        if (cancelled) return;
        setCandles(kRes.candles);
        setAnalysis(aRes);
        if (!symbols.includes(selectedSymbol)) {
          api.getTaSymbols().then((symRes) => setSymbols(symRes.symbols)).catch(() => {});
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setAnalysis(null);
        setCandles([]);
        setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedSymbol, selectedStrategy]);

  const symbolOptions = useMemo(() => {
    if (!selectedSymbol || symbols.includes(selectedSymbol)) return symbols;
    return [selectedSymbol, ...symbols];
  }, [symbols, selectedSymbol]);

  async function handleRunReplay() {
    setReplayLoading(true);
    setError(null);
    try {
      const res = await api.runTaReplay({
        strategy: selectedStrategy,
        symbols: replayScope === "single" ? [selectedSymbol] : undefined,
        start_date: replayStart,
      });
      setReplayResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setReplayLoading(false);
    }
  }

  const activeStrat = strategies.find((s) => s.id === selectedStrategy);

  const chartMarkers = useMemo(() => {
    if (!replayResult) return [];
    const symTrades = replayResult.trades.filter((t) => t.symbol === selectedSymbol);
    const markers: { time: number; position: "belowBar" | "aboveBar"; color: string; shape: "arrowUp" | "arrowDown"; text: string }[] = [];
    for (const t of symTrades) {
      markers.push({
        time: t.entry_time,
        position: "belowBar",
        color: "#137a4b",
        shape: "arrowUp",
        text: "IN",
      });
      markers.push({
        time: t.exit_time,
        position: "aboveBar",
        color: t.r_multiple >= 0 ? "#0070f3" : "#c50000",
        shape: "arrowDown",
        text: `${t.r_multiple >= 0 ? "+" : ""}${t.r_multiple.toFixed(1)}R`,
      });
    }
    return markers;
  }, [replayResult, selectedSymbol]);

  return (
    <div>
      {embedded ? (
        <div style={{ marginBottom: 14, fontSize: 12.5, color: "var(--muted)" }}>
          {t("当前标的：", "Active Symbol: ")}
          <strong className="mono" style={{ color: "var(--ink)" }}>{selectedSymbol}</strong>{" "}
          ·{" "}
          {t(
            "基于本地日线归档的策略指标叠加、交易计划与 point-in-time 回放验证（可在页面顶部切换币种）。",
            "Daily strategy overlays, trade plan, and point-in-time replay (switch symbol at top bar).",
          )}
        </div>
      ) : (
        <div className="page-header">
          <div>
            <div className="page-eyebrow">PROJECT · SINGLE COIN TA LAB</div>
            <h1 className="page-title">{t("单币技术面实验室", "Single-Coin TA Lab")}</h1>
            <p className="page-desc">
              {t(
                "基于本地日线归档的多策略对比、技术指标叠加与 point-in-time 回放验证。",
                "Multi-strategy overlays and point-in-time historical replay on daily candles.",
              )}
            </p>
          </div>

          <div className="actions-row">
            <select
              className="select"
              value={selectedStrategy}
              onChange={(e) => {
                setSelectedStrategy(e.target.value);
                setReplayResult(null);
              }}
            >
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {localizeStrategyName(locale, s.id, s.name)}
                </option>
              ))}
            </select>

            <SymbolPicker
              value={selectedSymbol}
              symbols={symbolOptions}
              onChange={(next) => {
                setSelectedSymbol(next);
                setReplayResult(null);
                onSymbolChange?.(next);
              }}
            />
          </div>
        </div>
      )}

      <div className="banner banner-warn">
        <div>
          <strong>
            <FlaskConical size={14} style={{ verticalAlign: "middle", marginRight: 6 }} />
            {t("研究隔离状态：", "Research Isolation: ")}
            {activeStrat ? localizeStrategyName(locale, activeStrat.id, activeStrat.name) : ""} —{" "}
            {t("预注册统计检验未通过", "Pre-registered gates not passed")}
          </strong>
          <div style={{ marginTop: 4, fontSize: 12.5 }}>
            {activeStrat
              ? localizeStrategySummary(locale, activeStrat.id, activeStrat.summary)
              : t(
                  researchNote,
                  "Kept in research isolation until out-of-sample expectancy and walk-forward gates pass.",
                )}
          </div>
        </div>
        <span className="badge badge-danger">RESEARCH ONLY</span>
      </div>

      {error && <div className="banner banner-danger">{error}</div>}

      {activeStrat && activeStrat.gates.length > 0 && (
        <div className="card" style={{ marginBottom: 16 }}>
          <div className="section-title">{t("预注册验证门限明细", "Pre-Registered Validation Gates")}</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 8 }}>
            {activeStrat.gates.map((g) => {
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
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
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

      <div className="split-grid">
        <div className="card">
          <div className="section-title">
            <span>{selectedSymbol} · {t("日线 K线与策略叠加", "Daily Candles & Overlays")}</span>
            <span className="mono" style={{ fontSize: 11.5, color: "var(--mute)" }}>
              {t(`历史 ${analysis?.bar_count ?? 0} 根日线`, `${analysis?.bar_count ?? 0} bars`)}
            </span>
          </div>
          {loading ? (
            <div style={{ height: 380, display: "flex", alignItems: "center", justifyContent: "center", color: "var(--mute)" }}>
              {t(`加载 ${selectedSymbol} 日线数据与技术面中...`, `Loading ${selectedSymbol} candles & TA...`)}
            </div>
          ) : (
            <CandleChart
              candles={candles}
              lines={analysis?.overlays.lines ?? []}
              priceLines={analysis?.overlays.price_lines ?? []}
              markers={chartMarkers}
              height={380}
            />
          )}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card">
            <div className="section-title">
              <span>{t("当前截面读数", "Current Snapshot")}</span>
              {analysis && (
                <span
                  className={
                    analysis.signal.triggered ? "badge badge-ok" : "badge badge-neutral"
                  }
                >
                  {localizeTaRegimeState(locale, analysis.regime.state)} · {analysis.signal.triggered ? t("信号触发", "Triggered") : t("未触发", "Idle")}
                </span>
              )}
            </div>

            {analysis && (
              <>
                <div className="kpi-grid" style={{ marginBottom: 12 }}>
                  <div className="kpi-card">
                    <div className="kpi-label">{t("参考入场价", "REF ENTRY")}</div>
                    <div className="kpi-value">{fmtPrice(analysis.signal.entry_price)}</div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">
                      <TermTip termId="donchian_atr">{t("初始止损价", "INITIAL STOP")}</TermTip>
                    </div>
                    <div className="kpi-value text-neg">{fmtPrice(analysis.signal.stop_price)}</div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">
                      <TermTip termId="donchian_atr">{t("止损距离", "STOP DIST")}</TermTip>
                    </div>
                    <div className="kpi-value">
                      {analysis.signal.stop_distance_pct !== null
                        ? fmtPct(analysis.signal.stop_distance_pct)
                        : "-"}
                    </div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">{t("90日相对BTC", "90D RS VS BTC")}</div>
                    <div className="kpi-value">
                      {analysis.regime.rs_vs_btc_pp !== null
                        ? fmtPct(analysis.regime.rs_vs_btc_pp)
                        : "-"}
                    </div>
                  </div>
                </div>

                {analysis.regime.reasons.length > 0 && (
                  <div style={{ fontSize: 12.5, color: "var(--body)", marginBottom: 8 }}>
                    {t("状态依据：", "Regime notes: ")}
                    {analysis.regime.reasons
                      .map((r) => localizeTaNote(locale, r))
                      .join(locale === "en" ? "; " : "；")}
                  </div>
                )}
                {analysis.signal.notes.length > 0 && (
                  <div style={{ fontSize: 12.5, color: "var(--mute)" }}>
                    {analysis.signal.notes.map((n) => localizeTaNote(locale, n)).join(" · ")}
                  </div>
                )}
                {analysis.plan && (
                  <div className="banner banner-info" style={{ marginTop: 12, marginBottom: 0 }}>
                    {t("理论风险预算仓位：", "Risk-budgeted notional: ")}
                    {fmtUsd(analysis.plan.notional_usd)} ({localizeBinding(locale, analysis.plan.binding)})
                  </div>
                )}
              </>
            )}
          </div>

          <div className="card">
            <div className="section-title">{t("Point-in-Time 策略回放", "Point-in-Time Replay")}</div>
            <div className="actions-row" style={{ marginBottom: 12 }}>
              <select
                className="select"
                value={replayScope}
                onChange={(e) => setReplayScope(e.target.value as "single" | "pool")}
              >
                <option value="single">{t("仅", "Only")} {selectedSymbol}</option>
                <option value="pool">{t("24 币基准池", "24-Coin Benchmark Pool")}</option>
              </select>
              <label style={{ fontSize: 12, display: "inline-flex", alignItems: "center", gap: 6 }}>
                <span>{t("回放起点", "Start")}</span>
                <input
                  className="input mono"
                  type="date"
                  value={replayStart}
                  onChange={(e) => setReplayStart(e.target.value)}
                />
                <span style={{ color: "var(--muted)" }}>{t("至今", "to Present")}</span>
              </label>
              <button
                className="btn btn-primary"
                onClick={handleRunReplay}
                disabled={replayLoading}
              >
                <Play size={14} />
                {replayLoading ? t("回放中...", "Running...") : t("运行回放", "Run Replay")}
              </button>
            </div>

            {replayResult && (
              <>
                <div className="kpi-grid" style={{ marginBottom: 12 }}>
                  <div className="kpi-card">
                    <div className="kpi-label">{t("成交笔数", "TRADES")}</div>
                    <div className="kpi-value">{replayResult.summary.trades}</div>
                    <div className="kpi-sub">{t("胜率", "Win")} {replayResult.summary.win_rate_pct}%</div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">
                      <TermTip termId="r_multiple_corr">{t("单笔净期望", "NET EXPECTANCY")}</TermTip>
                    </div>
                    <div
                      className={`kpi-value ${
                        replayResult.summary.expectancy_r >= 0 ? "text-pos" : "text-neg"
                      }`}
                    >
                      {replayResult.summary.expectancy_r >= 0 ? "+" : ""}
                      {replayResult.summary.expectancy_r}R
                    </div>
                    <div className="kpi-sub">
                      PF {replayResult.summary.profit_factor ?? "∞"}
                    </div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">
                      <TermTip termId="sharpe_calmar">{t("净收益 / 最大回撤", "RETURN / MAXDD")}</TermTip>
                    </div>
                    <div className="kpi-value">{fmtPct(replayResult.summary.net_return_pct)}</div>
                    <div className="kpi-sub">DD {replayResult.summary.max_drawdown_pct}%</div>
                  </div>
                </div>

                <div className="table-wrap" style={{ maxHeight: 240, overflowY: "auto" }}>
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>{t("币种", "Coin")}</th>
                        <th>{t("入场价", "Entry")}</th>
                        <th>{t("出场价", "Exit")}</th>
                        <th><TermTip termId="r_multiple_corr">{t("净R", "Net R")}</TermTip></th>
                        <th>{t("持有(天)", "Days")}</th>
                        <th>{t("原因", "Reason")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...replayResult.trades].reverse().slice(0, 30).map((t, idx) => (
                        <tr key={`${t.symbol}-${t.entry_time}-${idx}`}>
                          <td className="mono">{t.symbol}</td>
                          <td className="num">{fmtPrice(t.entry_price)}</td>
                          <td className="num">{fmtPrice(t.exit_price)}</td>
                          <td className={`num ${t.r_multiple >= 0 ? "text-pos" : "text-neg"}`}>
                            {t.r_multiple >= 0 ? "+" : ""}
                            {t.r_multiple.toFixed(2)}R
                          </td>
                          <td className="num">{t.holding_days}</td>
                          <td style={{ fontSize: 12, color: "var(--mute)" }}>{t.exit_reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
