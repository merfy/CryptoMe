import { ChevronDown, ChevronUp, FlaskConical } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { SymbolPicker } from "../components/SymbolPicker";
import { useI18n } from "../i18n";
import { localizeStrategyName, localizeTaRegimeState } from "../i18n/domainLabels";
import type {
  ResearchProject,
  StrategyMeta,
  StrategyValidationReport,
  TaAnalysisResult,
  TsmomSignalsResponse,
  XsRankingsResponse,
} from "../types";
import { SingleCoinTaPage } from "./SingleCoinTaPage";
import { TsmomPage } from "./TsmomPage";
import { XsMomentumPage } from "./XsMomentumPage";

export const PORTFOLIO_STRATEGY_IDS = new Set(["tsmom_ensemble_v1", "xs_momentum_v1"]);

const FALLBACK_TA_STRATEGIES: StrategyMeta[] = [
  {
    id: "donchian_v01",
    name: "日线趋势唐奇安突破",
    version: "v0.1",
    status: "research_failed",
    summary: "210日均线上升状态 + 20日唐奇安突破 + 2x/3x ATR 追踪止损。",
    validation_passed: false,
    gates: [],
  },
  {
    id: "price_action_v02",
    name: "Brando 独立防守事件",
    version: "v0.2",
    status: "research_failed",
    summary: "7 天 / 1 ATR 独立防守事件定义水平位。",
    validation_passed: false,
    gates: [],
  },
];

type ScorecardFilter = "all" | "single_coin" | "portfolio" | "passed";

interface StrategyLabPageProps {
  projects: ResearchProject[];
  activeStrategy: string;
  initialSymbol?: string | null;
  watchedSymbols?: Set<string>;
  onStrategyChange: (strategyId: string) => void;
  onSymbolChange?: (symbol: string) => void;
  onPaperUpdated: () => void;
}

interface ScorecardRow {
  key: string;
  projectId: string;
  strategyId: string;
  name: string;
  kind: "single_coin" | "portfolio";
  scopeLabel: string;
  scopeBadgeCls: string;
  liveSignalText: string;
  liveSignalCls: string;
  benchmarkText: string;
  gatesPassed: number;
  gatesTotal: number;
  status: StrategyMeta["status"];
}

function statusBadge(
  status: StrategyMeta["status"],
  t: (zh: string, en: string) => string,
): { label: string; cls: string } {
  switch (status) {
    case "paper_ready":
      return { label: t("可进模拟盘", "Paper Ready"), cls: "badge badge-ok" };
    case "live_ready":
      return { label: t("可实盘", "Live Ready"), cls: "badge badge-blue" };
    case "research_active":
      return { label: t("研究中", "Active Research"), cls: "badge badge-neutral" };
    case "research_failed":
    default:
      return { label: t("研究隔离", "Research Only"), cls: "badge badge-warn" };
  }
}

export function StrategyLabPage({
  projects,
  activeStrategy,
  initialSymbol,
  watchedSymbols,
  onStrategyChange,
  onSymbolChange,
  onPaperUpdated,
}: StrategyLabPageProps) {
  const { locale, t } = useI18n();
  const [taStrategies, setTaStrategies] = useState<StrategyMeta[]>([]);
  const [taSymbols, setTaSymbols] = useState<string[]>([]);
  const [selectedSymbol, setSelectedSymbol] = useState<string>(
    (initialSymbol || "BTCUSDT").trim().toUpperCase(),
  );
  const [tsmomVal, setTsmomVal] = useState<StrategyValidationReport | null>(null);
  const [xsVal, setXsVal] = useState<StrategyValidationReport | null>(null);
  const [tsmomSignals, setTsmomSignals] = useState<TsmomSignalsResponse | null>(null);
  const [xsRankings, setXsRankings] = useState<XsRankingsResponse | null>(null);
  const [coinAnalyses, setCoinAnalyses] = useState<Record<string, TaAnalysisResult | null>>({});
  const [coinEvalLoading, setCoinEvalLoading] = useState(false);
  const [scorecardExpanded, setScorecardExpanded] = useState(true);
  const [filter, setFilter] = useState<ScorecardFilter>("all");

  useEffect(() => {
    if (initialSymbol) {
      setSelectedSymbol(initialSymbol.trim().toUpperCase());
    }
  }, [initialSymbol]);

  const activeSymbol = selectedSymbol.trim().toUpperCase() || "BTCUSDT";

  function handleSelectSymbol(sym: string) {
    const next = sym.trim().toUpperCase();
    if (!next) return;
    setSelectedSymbol(next);
    onSymbolChange?.(next);
  }

  const activeKind: "tsmom" | "xs" | "single" =
    activeStrategy === "tsmom_ensemble_v1"
      ? "tsmom"
      : activeStrategy === "xs_momentum_v1"
        ? "xs"
        : "single";

  const [lastSingleStrategy, setLastSingleStrategy] = useState<string>(() =>
    PORTFOLIO_STRATEGY_IDS.has(activeStrategy) ? "donchian_v01" : activeStrategy,
  );
  const [visited, setVisited] = useState<{ single: boolean; tsmom: boolean; xs: boolean }>(() => ({
    single: activeKind === "single",
    tsmom: activeKind === "tsmom",
    xs: activeKind === "xs",
  }));

  useEffect(() => {
    setVisited((prev) => (prev[activeKind] ? prev : { ...prev, [activeKind]: true }));
    if (!PORTFOLIO_STRATEGY_IDS.has(activeStrategy)) {
      setLastSingleStrategy(activeStrategy);
    }
  }, [activeKind, activeStrategy]);

  const labProjects = useMemo(
    () => projects.filter((p) => p.ui_mode === "strategy_lab"),
    [projects],
  );

  useEffect(() => {
    let cancelled = false;
    Promise.allSettled([
      api.getTaStrategies(),
      api.getTaSymbols(),
      api.getTsmomValidation(),
      api.getXsValidation(),
      api.getTsmomSignals(0.25),
      api.getXsRankings(),
    ]).then(([taRes, symsRes, tsmomRes, xsRes, tsmomSigRes, xsRankRes]) => {
      if (cancelled) return;
      if (taRes.status === "fulfilled") {
        setTaStrategies(taRes.value.items);
      }
      if (symsRes.status === "fulfilled") {
        setTaSymbols(symsRes.value.symbols);
      }
      if (tsmomRes.status === "fulfilled") {
        setTsmomVal(tsmomRes.value);
      }
      if (xsRes.status === "fulfilled") {
        setXsVal(xsRes.value);
      }
      if (tsmomSigRes.status === "fulfilled") {
        setTsmomSignals(tsmomSigRes.value);
      }
      if (xsRankRes.status === "fulfilled") {
        setXsRankings(xsRankRes.value);
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const taStrategyIds = useMemo(() => {
    const taProj = labProjects.find((p) => p.id === "single-coin-ta");
    const list =
      taStrategies.length > 0
        ? taStrategies
        : taProj?.strategies && taProj.strategies.length > 0
          ? taProj.strategies
          : FALLBACK_TA_STRATEGIES;
    return list.map((s) => s.id);
  }, [labProjects, taStrategies]);

  const taStrategyIdsKey = taStrategyIds.join(",");

  useEffect(() => {
    if (!activeSymbol || taStrategyIds.length === 0) return;
    let cancelled = false;
    setCoinEvalLoading(true);
    Promise.allSettled(
      taStrategyIds.map((id) => api.analyzeTa(activeSymbol, id, 240, true)),
    ).then((results) => {
      if (cancelled) return;
      const next: Record<string, TaAnalysisResult | null> = {};
      taStrategyIds.forEach((id, idx) => {
        const res = results[idx];
        next[id] = res.status === "fulfilled" ? res.value : null;
      });
      setCoinAnalyses(next);
      setCoinEvalLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [activeSymbol, taStrategyIdsKey]);

  const rows = useMemo<ScorecardRow[]>(() => {
    const items: ScorecardRow[] = [];

    const taProj = labProjects.find((p) => p.id === "single-coin-ta");
    const taList =
      taStrategies.length > 0
        ? taStrategies
        : taProj?.strategies && taProj.strategies.length > 0
          ? taProj.strategies
          : FALLBACK_TA_STRATEGIES;

    for (const strat of taList) {
      const gates = strat.gates || [];
      const passedCount = gates.filter((g) => g.passed).length;
      const evalRes = coinAnalyses[strat.id];
      let liveSignalText = coinEvalLoading
        ? t("评估中...", "Evaluating...")
        : t("暂无本地日线", "No local daily bars");
      let liveSignalCls = "badge badge-neutral";

      if (evalRes) {
        if (evalRes.signal.triggered) {
          const stopDist = evalRes.signal.stop_distance_pct;
          liveSignalText =
            stopDist !== null
              ? t(`触发信号 · 止损距 ${stopDist.toFixed(1)}%`, `Triggered · Stop ${stopDist.toFixed(1)}%`)
              : t("触发信号", "Triggered");
          liveSignalCls = "badge badge-ok";
        } else if (evalRes.regime.tradable) {
          liveSignalText = t("趋势可交易 · 待突破", "Tradable · Await Breakout");
          liveSignalCls = "badge badge-blue";
        } else {
          const stateText = localizeTaRegimeState(locale, evalRes.regime.state);
          liveSignalText =
            locale === "en"
              ? stateText
                ? `Filtered · ${stateText}`
                : "Filtered / Wait"
              : stateText || t("过滤观望", "Filtered / Wait");
          liveSignalCls = "badge badge-neutral";
        }
      }

      items.push({
        key: `single:${strat.id}`,
        projectId: "single-coin-ta",
        strategyId: strat.id,
        name: localizeStrategyName(locale, strat.id, strat.name),
        kind: "single_coin",
        scopeLabel: t("单币实时", "Per-Coin Live"),
        scopeBadgeCls: "badge badge-blue",
        liveSignalText,
        liveSignalCls,
        benchmarkText: t("事件/R倍（全池固定）", "Event / R-Mult (Fixed Pool)"),
        gatesPassed: passedCount,
        gatesTotal: gates.length,
        status: strat.status,
      });
    }

    const tsmomProj = labProjects.find((p) => p.id === "tsmom-ensemble");
    const tsmomMeta = tsmomProj?.strategies[0];
    if (tsmomProj || tsmomVal || projects.length === 0) {
      const gates = tsmomVal?.gates || tsmomMeta?.gates || [];
      const tsmomHit = tsmomSignals?.positions.find((p) => p.symbol === activeSymbol);
      let tsmomLiveText = tsmomSignals ? t("不在 Top15 池", "Outside Top15") : t("加载中...", "Loading...");
      let tsmomLiveCls = "badge badge-neutral";
      if (tsmomHit) {
        if (tsmomHit.target_weight_pct > 0) {
          tsmomLiveText = t(
            `持仓权重 ${tsmomHit.target_weight_pct.toFixed(1)}%`,
            `Weight ${tsmomHit.target_weight_pct.toFixed(1)}%`,
          );
          tsmomLiveCls = "badge badge-ok";
        } else {
          tsmomLiveText = t("Top15 池内 · 0%", "In Top15 · 0%");
          tsmomLiveCls = "badge badge-neutral";
        }
      }

      items.push({
        key: "tsmom:tsmom_ensemble_v1",
        projectId: "tsmom-ensemble",
        strategyId: "tsmom_ensemble_v1",
        name: localizeStrategyName(locale, "tsmom_ensemble_v1", tsmomMeta?.name || "多周期趋势集成"),
        kind: "portfolio",
        scopeLabel: t("Top15 组合池", "Top15 Pool"),
        scopeBadgeCls: "badge badge-neutral",
        liveSignalText: tsmomLiveText,
        liveSignalCls: tsmomLiveCls,
        benchmarkText: tsmomVal
          ? `${tsmomVal.metrics.sharpe.toFixed(2)} / ${tsmomVal.metrics.max_drawdown_pct.toFixed(1)}%`
          : "...",
        gatesPassed: gates.filter((g) => g.passed).length,
        gatesTotal: gates.length,
        status: tsmomVal?.status || tsmomMeta?.status || "research_failed",
      });
    }

    const xsProj = labProjects.find((p) => p.id === "xs-momentum");
    const xsMeta = xsProj?.strategies[0];
    if (xsProj || xsVal || projects.length === 0) {
      const gates = xsVal?.gates || xsMeta?.gates || [];
      const xsIdx = xsRankings?.rankings.findIndex((r) => r.symbol === activeSymbol) ?? -1;
      const xsHit = xsIdx >= 0 && xsRankings ? xsRankings.rankings[xsIdx] : null;
      let xsLiveText = xsRankings ? t("不在 Top20 池", "Outside Top20") : t("加载中...", "Loading...");
      let xsLiveCls = "badge badge-neutral";
      if (xsHit) {
        if (xsHit.selected) {
          xsLiveText = t(
            `入选 Top4 (#${xsIdx + 1} · ${xsHit.target_weight_pct.toFixed(1)}%)`,
            `Selected Top4 (#${xsIdx + 1} · ${xsHit.target_weight_pct.toFixed(1)}%)`,
          );
          xsLiveCls = "badge badge-ok";
        } else {
          xsLiveText = t(
            `Top20 第 #${xsIdx + 1} · 未入选`,
            `Top20 #${xsIdx + 1} · Excluded`,
          );
          xsLiveCls = "badge badge-neutral";
        }
      }

      items.push({
        key: "xs:xs_momentum_v1",
        projectId: "xs-momentum",
        strategyId: "xs_momentum_v1",
        name: localizeStrategyName(locale, "xs_momentum_v1", xsMeta?.name || "横截面动量周度轮动"),
        kind: "portfolio",
        scopeLabel: t("Top20 轮动池", "Top20 Pool"),
        scopeBadgeCls: "badge badge-neutral",
        liveSignalText: xsLiveText,
        liveSignalCls: xsLiveCls,
        benchmarkText: xsVal
          ? `${xsVal.metrics.sharpe.toFixed(2)} / ${xsVal.metrics.max_drawdown_pct.toFixed(1)}%`
          : "...",
        gatesPassed: gates.filter((g) => g.passed).length,
        gatesTotal: gates.length,
        status: xsVal?.status || xsMeta?.status || "research_failed",
      });
    }

    return items;
  }, [
    activeSymbol,
    coinAnalyses,
    coinEvalLoading,
    labProjects,
    locale,
    projects.length,
    t,
    taStrategies,
    tsmomSignals,
    tsmomVal,
    xsRankings,
    xsVal,
  ]);

  const filteredRows = useMemo(() => {
    if (filter === "all") return rows;
    if (filter === "passed") {
      return rows.filter((r) => r.status === "paper_ready" || r.status === "live_ready");
    }
    return rows.filter((r) => r.kind === filter);
  }, [rows, filter]);

  const passedStrategiesCount = useMemo(
    () => rows.filter((r) => r.status === "paper_ready" || r.status === "live_ready").length,
    [rows],
  );

  const quickSymbols = useMemo(() => {
    const core = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "SUIUSDT"];
    const pool = taSymbols.length > 0 ? new Set(taSymbols) : null;
    const seen = new Set<string>();
    const list: string[] = [];
    const add = (sym: string) => {
      const s = sym.trim().toUpperCase();
      if (!s || seen.has(s)) return;
      if (pool && !pool.has(s) && s !== activeSymbol) return;
      seen.add(s);
      list.push(s);
    };
    if (watchedSymbols) {
      for (const s of watchedSymbols) {
        if (list.length >= 6) break;
        add(s);
      }
    }
    for (const s of core) {
      if (list.length >= 6) break;
      add(s);
    }
    return list;
  }, [activeSymbol, taSymbols, watchedSymbols]);

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="page-eyebrow">UNIFIED RESEARCH WORKBENCH · STRATEGY LAB</div>
          <h1 className="page-title">{t("策略研究实验室", "Strategy Research Lab")}</h1>
          <p className="page-desc">
            {t(
              "聚合所有方向性单币择时与组合轮动策略的预注册验证记分板；后端各子项目模块仍保持完全独立。",
              "Unified scorecard across single-coin timing and portfolio rotation models with independent backend modules.",
            )}
          </p>
        </div>

        <div className="actions-row">
          <span className="badge badge-neutral mono">
            <FlaskConical size={12} style={{ marginRight: 4 }} />
            {t(
              `已登记 ${rows.length} 个方向性策略 · 通过 ${passedStrategiesCount}/${rows.length}`,
              `${rows.length} strategies · ${passedStrategiesCount}/${rows.length} passed`,
            )}
          </span>
        </div>
      </div>

      <div className="lab-symbol-bar card">
        <div className="lab-symbol-bar-left">
          <span className="kpi-label" style={{ marginBottom: 0 }}>
            {t("当前研究标的", "Active Symbol")}
          </span>
          <SymbolPicker
            value={activeSymbol}
            symbols={taSymbols}
            watchedSymbols={watchedSymbols}
            onChange={handleSelectSymbol}
          />
        </div>

        <div className="lab-symbol-quick">
          <span className="text-muted mono" style={{ fontSize: 11 }}>
            {t("快捷切换:", "Quick pick:")}
          </span>
          <div className="pill-tabs" style={{ flexWrap: "wrap" }}>
            {quickSymbols.map((sym) => (
              <button
                key={sym}
                type="button"
                className={sym === activeSymbol ? "pill-tab active mono" : "pill-tab mono"}
                onClick={() => handleSelectSymbol(sym)}
              >
                {sym.replace(/USDT$/, "")}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-header" style={{ flexWrap: "wrap", gap: 10 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span className="panel-title">{t("跨策略研究记分板", "Cross-Strategy Research Scorecard")}</span>
              <span className="badge badge-blue mono">{t("当前映射币种:", "Mapped:")} {activeSymbol}</span>
            </div>
            <div className="panel-sub">
              {t(
                `「全池历史基准」为策略在固定样本池上的样本外成绩，不随切换单币变化；「${activeSymbol} 实时映射」列随顶部研究标的实时联动。`,
                `"Pool Benchmark" reflects fixed out-of-sample universe validation; "${activeSymbol} Live Map" updates dynamically when switching the symbol above.`,
              )}
            </div>
          </div>

          <div className="actions-row">
            {scorecardExpanded && (
              <div className="pill-tabs">
                {(
                  [
                    ["all", t("全部", "All")],
                    ["single_coin", t("单币择时", "Single-Coin")],
                    ["portfolio", t("组合轮动", "Portfolio")],
                    ["passed", t("已通过", "Passed")],
                  ] as [ScorecardFilter, string][]
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    className={filter === key ? "pill-tab active" : "pill-tab"}
                    onClick={() => setFilter(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setScorecardExpanded((v) => !v)}
            >
              {scorecardExpanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
              {scorecardExpanded ? t("收起记分板", "Collapse") : t("展开记分板", "Expand")}
            </button>
          </div>
        </div>

        {scorecardExpanded ? (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("策略", "Strategy")}</th>
                  <th>{t("适用范围", "Scope")}</th>
                  <th>{activeSymbol} {t("实时映射", "Live Map")}</th>
                  <th>{t("全池基准 Sharpe / 回撤", "Pool Sharpe / MaxDD")}</th>
                  <th>{t("预注册门限", "Gates")}</th>
                  <th>{t("研究状态", "Status")}</th>
                </tr>
              </thead>
              <tbody>
                {filteredRows.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: "center", color: "var(--muted)", padding: 18 }}>
                      {t(
                        "当前筛选条件下暂无匹配策略（资金费率套利已通过独立门限，请查看左侧“资金费率套利”）。",
                        "No strategies match current filter (Funding Carry passed separately under Funding Carry).",
                      )}
                    </td>
                  </tr>
                ) : (
                  filteredRows.map((row) => {
                    const badge = statusBadge(row.status, t);
                    const isActiveRow = row.strategyId === activeStrategy;
                    return (
                      <tr
                        key={row.key}
                        onClick={() => onStrategyChange(row.strategyId)}
                        style={{
                          cursor: "pointer",
                          background: isActiveRow ? "var(--surface-hover, rgba(0, 112, 243, 0.04))" : undefined,
                        }}
                      >
                        <td>
                          <strong>{row.name}</strong>
                        </td>
                        <td>
                          <span className={row.scopeBadgeCls}>{row.scopeLabel}</span>
                        </td>
                        <td>
                          <span className={row.liveSignalCls}>{row.liveSignalText}</span>
                        </td>
                        <td className="mono">{row.benchmarkText}</td>
                        <td className="mono">
                          <span
                            className={
                              row.gatesTotal > 0 && row.gatesPassed === row.gatesTotal
                                ? "badge badge-ok"
                                : "badge badge-warn"
                            }
                          >
                            {row.gatesPassed}/{row.gatesTotal}
                          </span>
                        </td>
                        <td>
                          <span className={badge.cls}>{badge.label}</span>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="pill-tabs" style={{ flexWrap: "wrap", padding: "8px 12px" }}>
            {rows.map((row) => (
              <button
                key={row.strategyId}
                type="button"
                className={activeStrategy === row.strategyId ? "pill-tab active" : "pill-tab"}
                onClick={() => onStrategyChange(row.strategyId)}
              >
                {row.name}
              </button>
            ))}
          </div>
        )}
      </div>

      {visited.tsmom && (
        <div style={{ display: activeKind === "tsmom" ? "block" : "none" }}>
          <TsmomPage embedded onPaperUpdated={onPaperUpdated} />
        </div>
      )}
      {visited.xs && (
        <div style={{ display: activeKind === "xs" ? "block" : "none" }}>
          <XsMomentumPage embedded onPaperUpdated={onPaperUpdated} />
        </div>
      )}
      {visited.single && (
        <div style={{ display: activeKind === "single" ? "block" : "none" }}>
          <SingleCoinTaPage
            embedded
            initialSymbol={activeSymbol}
            initialStrategy={lastSingleStrategy}
            onSymbolChange={handleSelectSymbol}
          />
        </div>
      )}
    </div>
  );
}
