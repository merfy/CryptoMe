import { ChevronDown, ChevronRight, Clock, RefreshCw, Send, ShieldCheck, Star } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type {
  CandlePoint,
  EntryPlan,
  HistoryItem,
  ScanJobStatus,
  ScanSnapshot,
  ScannerCandidate,
} from "../types";
import { fmtPct, fmtPp, fmtPrice, fmtRvol, fmtUsd } from "../utils/format";
import { CandleChart } from "../components/CandleChart";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import {
  localizeBinding,
  localizeDataQuality,
  localizeScannerCondition,
  localizeTier,
  localizeTrancheLabel,
  localizeVetoDetail,
} from "../i18n/domainLabels";

interface ScannerPageProps {
  openPositionsCount: number;
  onPaperUpdated: () => void;
  onJumpToTa: (symbol: string) => void;
  scannerVersion?: number;
  scannerIntervalSec?: number;
  watchedSymbols?: Set<string>;
  onToggleWatch?: (symbol: string) => void;
  onOpenCoinHub?: (symbol: string) => void;
}

type TierFilter = "all" | "strong" | "watch";
type ChangeFilter = "all" | "changed" | "new";
type BatchGranularity = "runs" | "hourly" | "daily";

function fmtHm(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function fmtBucketKey(iso: string | null | undefined, mode: "hourly" | "daily"): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  if (mode === "daily") return `${mm}-${dd}`;
  return `${mm}-${dd} ${String(d.getHours()).padStart(2, "0")}:00`;
}

function fmtDurationLabel(
  runs: number,
  firstIso: string | null | undefined,
  currIso: string | null | undefined,
  intervalSec: number,
  isEn: boolean,
): string {
  let mins = Math.max(0, (runs - 1) * Math.round(intervalSec / 60));
  if (firstIso && currIso) {
    const t0 = Date.parse(firstIso);
    const t1 = Date.parse(currIso);
    if (!Number.isNaN(t0) && !Number.isNaN(t1) && t1 >= t0) {
      mins = Math.round((t1 - t0) / 60000);
    }
  }
  if (mins >= 60) {
    const hrs = (mins / 60).toFixed(mins >= 600 ? 0 : 1).replace(/\.0$/, "");
    return isEn ? `${hrs}h` : `${hrs} 小时`;
  }
  return isEn ? `${Math.max(15, mins)}m` : `${Math.max(15, mins)} 分钟`;
}

export function ScannerPage({
  openPositionsCount,
  onPaperUpdated,
  onJumpToTa,
  scannerVersion = 0,
  scannerIntervalSec = 900,
  watchedSymbols = new Set<string>(),
  onToggleWatch,
  onOpenCoinHub,
}: ScannerPageProps) {
  const { locale, t, fmtTime } = useI18n();
  const [snapshot, setSnapshot] = useState<ScanSnapshot | null>(null);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [selectedStamp, setSelectedStamp] = useState<string | null>(null);
  const [scanStatus, setScanStatus] = useState<ScanJobStatus | null>(null);
  const [tierFilter, setTierFilter] = useState<TierFilter>("all");
  const [changeFilter, setChangeFilter] = useState<ChangeFilter>("all");
  const [batchGranularity, setBatchGranularity] = useState<BatchGranularity>("hourly");
  const [removedOpen, setRemovedOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [showIssues, setShowIssues] = useState(true);
  const [onlyWatched, setOnlyWatched] = useState(false);
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);

  const [candles, setCandles] = useState<CandlePoint[]>([]);
  const [candleSource, setCandleSource] = useState<string>("none");
  const [candleLoading, setCandleLoading] = useState(false);

  const [equityUsd, setEquityUsd] = useState(10000);
  const [riskPct, setRiskPct] = useState(0.5);
  const [stopPct, setStopPct] = useState(8.0);
  const [customPlan, setCustomPlan] = useState<EntryPlan | null>(null);
  const [orderNotice, setOrderNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadInitial() {
    try {
      const [latest, hist, status] = await Promise.all([
        api.getScannerLatest(),
        api.getScannerHistory(96),
        api.getScanStatus(),
      ]);
      setSnapshot(latest);
      setHistory(hist.items);
      setScanStatus(status);
      if (latest.candidates.length > 0 && !selectedSymbol) {
        setSelectedSymbol(latest.candidates[0].symbol);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  useEffect(() => {
    void loadInitial();
  }, []);

  const prevVersionRef = useRef(scannerVersion);
  useEffect(() => {
    if (scannerVersion > 0 && scannerVersion !== prevVersionRef.current) {
      prevVersionRef.current = scannerVersion;
      if (!selectedStamp) {
        void loadInitial();
      }
    }
  }, [scannerVersion, selectedStamp]);

  useEffect(() => {
    if (!scanStatus?.running) return;
    const timer = window.setInterval(async () => {
      try {
        const next = await api.getScanStatus();
        setScanStatus(next);
        if (!next.running) {
          await loadInitial();
        }
      } catch {
        // ignore transient poll errors
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [scanStatus?.running]);

  const filteredCandidates = useMemo(() => {
    if (!snapshot) return [];
    const q = search.trim().toLowerCase();
    return snapshot.candidates.filter((c) => {
      if (tierFilter === "strong" && c.tier !== "强势候选") return false;
      if (tierFilter === "watch" && c.tier !== "观察候选") return false;
      if (changeFilter === "new" && !c.delta?.is_new_1h) return false;
      if (changeFilter === "changed") {
        const d = c.delta;
        const hasAny = Boolean(
          d &&
            (d.is_new_1h ||
              d.tier_change ||
              d.prev_score_text ||
              (d.rank_delta !== null && d.rank_delta !== 0)),
        );
        if (!hasAny) return false;
      }
      if (!showIssues && c.data_quality !== "正常") return false;
      if (onlyWatched && !watchedSymbols.has(c.symbol)) return false;
      if (!q) return true;
      return (
        c.symbol.toLowerCase().includes(q) ||
        c.name.toLowerCase().includes(q) ||
        c.asset.toLowerCase().includes(q)
      );
    });
  }, [snapshot, tierFilter, changeFilter, showIssues, onlyWatched, watchedSymbols, search]);

  const activeCandidate: ScannerCandidate | null = useMemo(() => {
    if (!snapshot) return null;
    return (
      filteredCandidates.find((c) => c.symbol === selectedSymbol) ??
      filteredCandidates[0] ??
      null
    );
  }, [snapshot, filteredCandidates, selectedSymbol]);

  useEffect(() => {
    if (!activeCandidate) {
      setCandles([]);
      setCustomPlan(null);
      return;
    }
    let cancelled = false;
    setCandleLoading(true);
    api
      .getKlines(activeCandidate.symbol, "1h", 168, true)
      .then((res) => {
        if (!cancelled) {
          setCandles(res.candles);
          setCandleSource(res.source);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setCandles([]);
          setCandleSource("none");
        }
      })
      .finally(() => {
        if (!cancelled) setCandleLoading(false);
      });

    api
      .getEntryPlan(activeCandidate.symbol, {
        price: activeCandidate.price,
        equity_usd: equityUsd,
        risk_pct: riskPct,
        stop_pct: stopPct,
        open_positions: openPositionsCount,
      })
      .then((plan) => {
        if (!cancelled) setCustomPlan(plan);
      })
      .catch(() => {
        if (!cancelled) setCustomPlan(null);
      });

    return () => {
      cancelled = true;
    };
  }, [activeCandidate?.symbol, activeCandidate?.price, equityUsd, riskPct, stopPct, openPositionsCount]);

  async function handleSelectHistory(stamp: string) {
    try {
      setSelectedStamp(stamp);
      const snap = await api.getScannerSnapshot(stamp);
      setSnapshot(snap);
      if (snap.candidates.length > 0) {
        setSelectedSymbol(snap.candidates[0].symbol);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleResetLatest() {
    setSelectedStamp(null);
    await loadInitial();
  }

  async function handleSendToPaper() {
    if (!activeCandidate || !customPlan || customPlan.notional_usd <= 0) return;
    setOrderNotice(null);
    try {
      const res = await api.submitPaperOrder({
        symbol: activeCandidate.symbol,
        notional_usd: Number(customPlan.notional_usd.toFixed(2)),
        price: activeCandidate.price,
        stop_price: Number(customPlan.stop_price.toFixed(8)),
        source_project: "momentum-scanner",
        strategy_id: "ross_crypto_6",
        notes: `Score ${activeCandidate.score_text} · ${localizeTier(locale, activeCandidate.tier)}`,
      });
      setOrderNotice(res.message);
      onPaperUpdated();
    } catch (err) {
      setOrderNotice(err instanceof Error ? err.message : String(err));
    }
  }

  const maxBatchCount = Math.max(
    1,
    ...history.map((h) => h.strong_count + h.watch_count),
  );

  const batchStripRef = useRef<HTMLDivElement | null>(null);
  const orderedHistory = useMemo(() => [...history].reverse(), [history]);

  type DisplayBatchNode =
    | {
        kind: "bar";
        key: string;
        item: HistoryItem;
        label: string;
        runCount: number;
        total: number;
        addedCount: number;
        removedCount: number;
        upgradedCount: number;
        downgradedCount: number;
        addedSymbols: string[];
        removedSymbols: string[];
        stamps: string[];
      }
    | {
        kind: "merged";
        key: string;
        startItem: HistoryItem;
        endItem: HistoryItem;
        count: number;
        total: number;
        stamps: string[];
      };

  const displayBatches = useMemo<DisplayBatchNode[]>(() => {
    if (orderedHistory.length === 0) return [];
    if (batchGranularity === "runs") {
      const nodes: DisplayBatchNode[] = [];
      let i = 0;
      while (i < orderedHistory.length) {
        const cur = orderedHistory[i];
        const hasChange = Boolean(cur.has_change);
        if (!hasChange) {
          let j = i;
          while (j + 1 < orderedHistory.length && !orderedHistory[j + 1].has_change) {
            j += 1;
          }
          const runLen = j - i + 1;
          if (runLen >= 2) {
            const slice = orderedHistory.slice(i, j + 1);
            const endItem = slice[slice.length - 1];
            nodes.push({
              kind: "merged",
              key: `merged-${slice[0].stamp}-${endItem.stamp}`,
              startItem: slice[0],
              endItem,
              count: runLen,
              total: endItem.strong_count + endItem.watch_count,
              stamps: slice.map((s) => s.stamp),
            });
            i = j + 1;
            continue;
          }
        }
        nodes.push({
          kind: "bar",
          key: cur.stamp,
          item: cur,
          label: fmtHm(cur.end_utc || cur.scan_started_utc),
          runCount: 1,
          total: cur.strong_count + cur.watch_count,
          addedCount: cur.added_count ?? 0,
          removedCount: cur.removed_count ?? 0,
          upgradedCount: cur.upgraded_count ?? 0,
          downgradedCount: cur.downgraded_count ?? 0,
          addedSymbols: cur.added_symbols ?? [],
          removedSymbols: cur.removed_symbols ?? [],
          stamps: [cur.stamp],
        });
        i += 1;
      }
      return nodes;
    }

    const bucketMap = new Map<string, HistoryItem[]>();
    for (const item of orderedHistory) {
      const bKey = fmtBucketKey(item.end_utc || item.scan_started_utc, batchGranularity) || item.stamp.slice(0, 10);
      const list = bucketMap.get(bKey);
      if (list) list.push(item);
      else bucketMap.set(bKey, [item]);
    }
    const nodes: DisplayBatchNode[] = [];
    for (const [label, items] of bucketMap.entries()) {
      const latest = items[items.length - 1];
      const addedSet = new Set<string>();
      const removedSet = new Set<string>();
      let up = 0;
      let down = 0;
      for (const it of items) {
        (it.added_symbols ?? []).forEach((s) => addedSet.add(s));
        (it.removed_symbols ?? []).forEach((s) => removedSet.add(s));
        up += it.upgraded_count ?? 0;
        down += it.downgraded_count ?? 0;
      }
      nodes.push({
        kind: "bar",
        key: `${batchGranularity}-${label}`,
        item: latest,
        label,
        runCount: items.length,
        total: latest.strong_count + latest.watch_count,
        addedCount: addedSet.size,
        removedCount: removedSet.size,
        upgradedCount: up,
        downgradedCount: down,
        addedSymbols: Array.from(addedSet),
        removedSymbols: Array.from(removedSet),
        stamps: items.map((s) => s.stamp),
      });
    }
    return nodes;
  }, [orderedHistory, batchGranularity]);

  const batchDateSpan = useMemo(() => {
    if (orderedHistory.length === 0) return "";
    const first = (orderedHistory[0].end_utc || orderedHistory[0].scan_started_utc || "").slice(0, 10);
    const last = (
      orderedHistory[orderedHistory.length - 1].end_utc ||
      orderedHistory[orderedHistory.length - 1].scan_started_utc ||
      ""
    ).slice(0, 10);
    if (!first && !last) return "";
    return first === last ? first : `${first} ~ ${last}`;
  }, [orderedHistory]);

  const nextScanHm = useMemo(() => {
    const baseIso = snapshot?.end_utc || snapshot?.scan_started_utc;
    if (!baseIso) return "";
    const ts = Date.parse(baseIso);
    if (Number.isNaN(ts)) return "";
    const next = new Date(ts + scannerIntervalSec * 1000);
    return `${String(next.getHours()).padStart(2, "0")}:${String(next.getMinutes()).padStart(2, "0")}`;
  }, [snapshot?.end_utc, snapshot?.scan_started_utc, scannerIntervalSec]);

  useEffect(() => {
    if (batchStripRef.current) {
      batchStripRef.current.scrollLeft = batchStripRef.current.scrollWidth;
    }
  }, [displayBatches]);

  const chartPriceLines = useMemo(() => {
    if (!customPlan) return [];
    return [
      ...customPlan.tranches.map((tr, i) => ({
        label: localizeTrancheLabel(locale, tr.label),
        price: tr.price,
        color: i === 0 ? "#171717" : "#0070f3",
      })),
      { label: "Stop", price: customPlan.stop_price, color: "#c50000" },
    ];
  }, [customPlan, locale]);

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="page-eyebrow">PROJECT · STRONG MOMENTUM SCANNER</div>
          <h1 className="page-title">{t("强势币动量扫描", "Strong Momentum Scan")}</h1>
          <p className="page-desc">
            {locale === "en"
              ? `Scanned ${snapshot?.counts.scanned ?? 0} USDT spot pairs · ${snapshot?.counts.strong ?? 0} strong / ${snapshot?.counts.watch ?? 0} watch`
              : (snapshot?.summary_line ?? "加载中...")}
            {selectedStamp ? ` · ${t("历史快照", "Snapshot")} ${selectedStamp}` : ""}
          </p>
        </div>

        <div className="actions-row">
          {selectedStamp && (
            <button className="btn" onClick={handleResetLatest}>
              {t("回到最新", "Back to Latest")}
            </button>
          )}
          <span className="badge badge-blue">
            {scanStatus?.running ? (
              <>
                <RefreshCw size={12} className="spin" />
                {t("后台定时扫描进行中...", "Scheduled scan running...")}
              </>
            ) : (
              <>
                <Clock size={12} />
                {t(
                  `后台每 ${Math.max(1, Math.round(scannerIntervalSec / 60))} 分钟自动扫描`,
                  `Auto-scan every ${Math.max(1, Math.round(scannerIntervalSec / 60))}m`,
                )}
              </>
            )}
          </span>
          {(snapshot?.end_utc || snapshot?.scan_started_utc) && (
            <span className="badge badge-neutral mono">
              {t("更新", "Updated")} {fmtTime(snapshot.end_utc || snapshot.scan_started_utc || "")}
            </span>
          )}
        </div>
      </div>

      {error && <div className="banner banner-danger">{error}</div>}
      {scanStatus?.last_error && (
        <div className="banner banner-warn">{t("上次扫描提示：", "Last scan note: ")}{scanStatus.last_error}</div>
      )}
      {snapshot?.health_warning && (
        <div className="banner banner-danger">{snapshot.health_warning}</div>
      )}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">{t("5/5 强势候选", "5/5 STRONG")}</div>
          <div className="kpi-value text-pos">{snapshot?.counts.strong ?? 0}</div>
          <div className="kpi-sub">{t("扫描", "Scanned")} {snapshot?.counts.scanned ?? 0} {t("现货对", "spot pairs")}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">{t("4/5 观察候选", "4/5 WATCH")}</div>
          <div className="kpi-value">{snapshot?.counts.watch ?? 0}</div>
          <div className="kpi-sub">{t("精算", "Deep-checked")} {snapshot?.counts.full_computed ?? 0}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">{t("BTC 24h 基准", "BTC 24H BENCHMARK")}</div>
          <div
            className={`kpi-value ${
              (snapshot?.btc_change_24h_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
            }`}
          >
            {fmtPct(snapshot?.btc_change_24h_pct)}
          </div>
          <div className="kpi-sub">{t("RVOL 口径：", "RVOL basis: ")}{snapshot?.rvol_basis ?? "day"}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">{t("数据过滤与异常", "FILTERED / ISSUES")}</div>
          <div className="kpi-value">{snapshot?.counts.data_issue ?? 0}</div>
          <div className="kpi-sub">
            {t("已剔除代币化资产", "Tokenized excluded:")} {snapshot?.counts.excluded_tokenized ?? 0}
          </div>
        </div>
      </div>

      {snapshot?.diff && (
        <div className="scan-diff-bar" style={{ marginBottom: 14 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span className="mono" style={{ fontSize: 11.5, fontWeight: 600, color: "var(--ink)" }}>
              {t("本轮变化", "Run Diff")}
            </span>
            {snapshot.diff.has_change ? (
              <>
                {snapshot.diff.added.length > 0 && (
                  <span
                    className="badge badge-ok"
                    title={snapshot.diff.added.join(", ")}
                  >
                    +{snapshot.diff.added.length} {t("新进", "Added")}
                  </span>
                )}
                {snapshot.diff.removed.length > 0 && (
                  <span
                    className="badge badge-danger"
                    title={snapshot.diff.removed.join(", ")}
                  >
                    -{snapshot.diff.removed.length} {t("移出", "Removed")}
                  </span>
                )}
                {snapshot.diff.upgraded.length > 0 && (
                  <span
                    className="badge badge-blue"
                    title={snapshot.diff.upgraded.join(", ")}
                  >
                    ↑{snapshot.diff.upgraded.length} {t("观察→强势", "Upgraded")}
                  </span>
                )}
                {snapshot.diff.downgraded.length > 0 && (
                  <span
                    className="badge badge-warn"
                    title={snapshot.diff.downgraded.join(", ")}
                  >
                    ↓{snapshot.diff.downgraded.length} {t("强势→观察", "Downgraded")}
                  </span>
                )}
              </>
            ) : (
              <span style={{ fontSize: 12.5, color: "var(--body)" }}>
                {snapshot.diff.unchanged_streak_runs >= 2
                  ? t(
                      `候选与上一轮相同（已连续 ${snapshot.diff.unchanged_streak_runs} 轮，约 ${fmtDurationLabel(snapshot.diff.unchanged_streak_runs, snapshot.diff.unchanged_since_utc, snapshot.end_utc || snapshot.scan_started_utc, scannerIntervalSec, false)}）`,
                      `Unchanged from previous run (${snapshot.diff.unchanged_streak_runs} consecutive runs, ~${fmtDurationLabel(snapshot.diff.unchanged_streak_runs, snapshot.diff.unchanged_since_utc, snapshot.end_utc || snapshot.scan_started_utc, scannerIntervalSec, true)})`,
                    )
                  : t("候选名单与上一轮相同", "No roster changes vs previous run")}
              </span>
            )}
          </div>
          {!selectedStamp && nextScanHm && (
            <span className="mono text-muted" style={{ fontSize: 11.5 }}>
              {t(`下次扫描 ${nextScanHm}`, `Next scan ${nextScanHm}`)}
            </span>
          )}
        </div>
      )}

      <div className="split-grid">
        <div style={{ display: "flex", flexDirection: "column", gap: 16, minWidth: 0 }}>
          {history.length > 0 && (
            <div className="card">
          <div className="section-title" style={{ flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <span>{t("历史快照批次", "Historical Batches")}</span>
              <span className="mono text-muted" style={{ fontSize: 12, fontWeight: 400 }}>
                {batchDateSpan ? `${batchDateSpan} · ` : ""}{t(`共 ${history.length} 轮`, `${history.length} runs`)}
              </span>
            </div>
            <div className="pill-tabs">
              {(
                [
                  ["runs", t("逐轮", "Runs")],
                  ["hourly", t("按小时", "Hourly")],
                  ["daily", t("按天", "Daily")],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={batchGranularity === key ? "pill-tab active" : "pill-tab"}
                  onClick={() => setBatchGranularity(key)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <div className="batch-strip" ref={batchStripRef}>
            {displayBatches.map((node) => {
              if (node.kind === "merged") {
                const active = Boolean(selectedStamp && node.stamps.includes(selectedStamp));
                const tStart = fmtHm(node.startItem.end_utc || node.startItem.scan_started_utc);
                const tEnd = fmtHm(node.endItem.end_utc || node.endItem.scan_started_utc);
                const pct = Math.max(8, Math.round((node.total / maxBatchCount) * 44));
                return (
                  <button
                    key={node.key}
                    type="button"
                    className={active ? "batch-merged-btn active" : "batch-merged-btn"}
                    onClick={() => handleSelectHistory(node.endItem.stamp)}
                    title={`${tStart}–${tEnd} · ${t(`${node.count} 轮无变化`, `${node.count} unchanged runs`)} · ${t("强势", "Strong")} ${node.endItem.strong_count} / ${t("观察", "Watch")} ${node.endItem.watch_count}`}
                  >
                    <span className="batch-merged-label mono">
                      {tStart && tEnd ? `${tStart}–${tEnd}` : ""} · {t(`${node.count}轮同`, `${node.count}x`)}
                    </span>
                    <div className="batch-merged-bar" style={{ height: Math.max(6, Math.round(pct * 0.5)) }} />
                  </button>
                );
              }
              const pct = Math.max(8, Math.round((node.total / maxBatchCount) * 52));
              const active = Boolean(selectedStamp && node.stamps.includes(selectedStamp));
              const hasAdd = node.addedCount > 0 || node.upgradedCount > 0;
              const hasRem = node.removedCount > 0 || node.downgradedCount > 0;
              const changeSummary = [
                node.addedSymbols.length > 0 ? `+${node.addedSymbols.join(",")}` : "",
                node.removedSymbols.length > 0 ? `-${node.removedSymbols.join(",")}` : "",
              ]
                .filter(Boolean)
                .join(" ");
              return (
                <button
                  key={node.key}
                  type="button"
                  className={active ? "batch-bar-btn active" : "batch-bar-btn"}
                  onClick={() => handleSelectHistory(node.item.stamp)}
                  title={`${node.label || fmtTime(node.item.end_utc || node.item.scan_started_utc)}${node.runCount > 1 ? ` (${node.runCount} ${t("轮", "runs")})` : ""} · ${t("强势", "Strong")} ${node.item.strong_count} / ${t("观察", "Watch")} ${node.item.watch_count}${changeSummary ? ` · ${changeSummary}` : ""}`}
                >
                  <div className="batch-change-dots">
                    {hasAdd && <span className="batch-dot batch-dot-add" />}
                    {hasRem && <span className="batch-dot batch-dot-rem" />}
                  </div>
                  <div className="batch-bar" style={{ height: pct }} />
                </button>
              );
            })}
          </div>
        </div>
      )}

        <div className="card">
          <div className="section-title" style={{ flexWrap: "wrap" }}>
            <span>{t("候选队列", "Candidates")} ({filteredCandidates.length})</span>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <div className="pill-tabs">
                {(
                  [
                    ["all", t("全部", "All")],
                    ["changed", t("仅变化", "Changed")],
                    ["new", t("新进", "New")],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    className={changeFilter === key ? "pill-tab active" : "pill-tab"}
                    onClick={() => setChangeFilter(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <div className="pill-tabs">
                {(
                  [
                    ["all", t("全档", "All Tiers")],
                    ["strong", t("强势", "Strong")],
                    ["watch", t("观察", "Watch")],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    className={tierFilter === key ? "pill-tab active" : "pill-tab"}
                    onClick={() => setTierFilter(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="actions-row" style={{ marginBottom: 12 }}>
            <input
              className="input"
              style={{ flex: 1, minWidth: 160 }}
              placeholder={t("搜索交易对 / 币名...", "Search symbol or name...")}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, color: "var(--body)" }}>
              <input
                type="checkbox"
                checked={showIssues}
                onChange={(e) => setShowIssues(e.target.checked)}
              />
              {t("显示映射/数据异常", "Show data issues")}
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, color: "var(--body)" }}>
              <input
                type="checkbox"
                checked={onlyWatched}
                onChange={(e) => setOnlyWatched(e.target.checked)}
              />
              {t("仅看自选", "Watchlist only")}
            </label>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("币种", "Coin")}</th>
                  <th>{t("档位", "Tier")}</th>
                  <th>{t("现价", "Price")}</th>
                  <th>24h</th>
                  <th><TermTip termId="rvol50">RVOL50</TermTip></th>
                  <th>{t("市值", "MCap")}</th>
                  <th>{t("跑赢BTC", "vs BTC")}</th>
                  <th>{t("得分 / 否决", "Score / Veto")}</th>
                </tr>
              </thead>
              <tbody>
                {filteredCandidates.map((c) => {
                  const selected = activeCandidate?.symbol === c.symbol;
                  return (
                    <tr
                      key={c.symbol}
                      className={selected ? "selected" : ""}
                      onClick={() => {
                        setSelectedSymbol(c.symbol);
                        setOrderNotice(null);
                      }}
                    >
                      <td>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          {onToggleWatch && (
                            <button
                              type="button"
                              className={watchedSymbols.has(c.symbol) ? "star-btn active" : "star-btn"}
                              onClick={(e) => {
                                e.stopPropagation();
                                onToggleWatch(c.symbol);
                              }}
                              title={watchedSymbols.has(c.symbol) ? "取消关注" : "加入关注"}
                            >
                              <Star size={13} fill={watchedSymbols.has(c.symbol) ? "currentColor" : "none"} />
                            </button>
                          )}
                          <div>
                            <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                              <span style={{ fontWeight: 600 }}>{c.symbol}</span>
                              {c.delta?.is_new_1h && (
                                <span className="delta-chip delta-chip-new">{t("新进", "NEW")}</span>
                              )}
                              {c.delta?.rank_delta !== null &&
                                c.delta?.rank_delta !== undefined &&
                                c.delta.rank_delta !== 0 && (
                                  <span
                                    className={`mono delta-chip ${
                                      c.delta.rank_delta > 0 ? "delta-chip-up" : "delta-chip-down"
                                    }`}
                                  >
                                    {c.delta.rank_delta > 0 ? `↑${c.delta.rank_delta}` : `↓${Math.abs(c.delta.rank_delta)}`}
                                  </span>
                                )}
                            </div>
                            <div style={{ fontSize: 11.5, color: "var(--mute)", display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              <span>{c.name}</span>
                              {c.delta && c.delta.streak_runs >= 2 && (
                                <span className="mono" style={{ fontSize: 10.5 }}>
                                  · {t("在榜", "In")}{" "}
                                  {fmtDurationLabel(
                                    c.delta.streak_runs,
                                    c.delta.first_seen_utc,
                                    snapshot?.end_utc || snapshot?.scan_started_utc,
                                    scannerIntervalSec,
                                    locale === "en",
                                  )}
                                  /{c.delta.streak_runs}{t("轮", "r")}
                                  {c.delta.since_entry_pct !== null && (
                                    <span
                                      className={c.delta.since_entry_pct >= 0 ? "text-pos" : "text-neg"}
                                      style={{ marginLeft: 4 }}
                                    >
                                      ({c.delta.since_entry_pct >= 0 ? "+" : ""}
                                      {c.delta.since_entry_pct.toFixed(1)}%)
                                    </span>
                                  )}
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td>
                        <div style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          <span
                            className={
                              c.tier === "强势候选"
                                ? "badge badge-ok"
                                : c.tier === "观察候选"
                                  ? "badge badge-warn"
                                  : "badge badge-neutral"
                            }
                          >
                            {localizeTier(locale, c.tier)}
                          </span>
                          {c.delta?.tier_change === "upgraded" && (
                            <span className="text-pos mono" style={{ fontSize: 11, fontWeight: 700 }} title={t("由观察升至强势", "Upgraded Watch → Strong")}>
                              ↑
                            </span>
                          )}
                          {c.delta?.tier_change === "downgraded" && (
                            <span className="text-neg mono" style={{ fontSize: 11, fontWeight: 700 }} title={t("由强势降至观察", "Downgraded Strong → Watch")}>
                              ↓
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="num">{fmtPrice(c.price)}</td>
                      <td className={`num ${(c.change_24h_pct ?? 0) >= 0 ? "text-pos" : "text-neg"}`}>
                        {fmtPct(c.change_24h_pct)}
                      </td>
                      <td className="num">{fmtRvol(c.rvol50)}</td>
                      <td className="num">{fmtUsd(c.market_cap_usd)}</td>
                      <td className="num">{fmtPp(c.rel_strength_pp)}</td>
                      <td>
                        <span className="mono" style={{ marginRight: 6 }}>
                          {c.delta?.prev_score_text && (
                            <span className="text-muted" style={{ fontSize: 11 }}>
                              {c.delta.prev_score_text}→
                            </span>
                          )}
                          {c.score_text}
                        </span>
                        {c.blocking_veto_codes.length > 0 ? (
                          <span className="badge badge-danger">{c.blocking_veto_codes.length} {t("否决", "veto")}</span>
                        ) : (
                          <span className="badge badge-ok">{t("通过", "Pass")}</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {filteredCandidates.length === 0 && (
                  <tr>
                    <td colSpan={8} style={{ textAlign: "center", color: "var(--mute)", padding: 28 }}>
                      {t("当前筛选条件下没有候选币", "No candidates match current filters")}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {(snapshot?.recently_removed?.length ?? 0) > 0 && (
            <div className="removed-drawer">
              <button
                type="button"
                className="removed-drawer-toggle"
                onClick={() => setRemovedOpen((v) => !v)}
              >
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  {removedOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                  {t(
                    `最近 24h 移出名单 (${snapshot!.recently_removed!.length})`,
                    `Recently Removed · 24h (${snapshot!.recently_removed!.length})`,
                  )}
                </span>
                <span className="text-muted" style={{ fontSize: 11.5 }}>
                  {removedOpen ? t("收起", "Hide") : t("展开查看原因", "Show details")}
                </span>
              </button>
              {removedOpen && (
                <div className="removed-drawer-list">
                  {snapshot!.recently_removed!.map((rem) => {
                    const reasonLabel =
                      rem.reason_code === "vetoed"
                        ? t(
                            `触发否决${rem.last_blocking_veto_codes.length ? ` (${rem.last_blocking_veto_codes[0]})` : ""}`,
                            `Vetoed${rem.last_blocking_veto_codes.length ? ` (${rem.last_blocking_veto_codes[0]})` : ""}`,
                          )
                        : rem.reason_code === "momentum_faded"
                          ? t("24h 涨幅/动量回落", "Momentum faded")
                          : t("跌出筛选条件", "Dropped from screen");
                    return (
                      <div key={rem.symbol} className="removed-row">
                        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                          {onOpenCoinHub ? (
                            <button
                              type="button"
                              className="btn btn-sm mono"
                              style={{ height: 22, padding: "0 7px", fontSize: 11.5 }}
                              onClick={() => onOpenCoinHub(rem.symbol)}
                            >
                              {rem.symbol}
                            </button>
                          ) : (
                            <strong className="mono" style={{ fontSize: 12 }}>{rem.symbol}</strong>
                          )}
                          <span className="badge badge-neutral" style={{ fontSize: 10.5 }}>
                            {localizeTier(locale, rem.last_tier)} · {rem.last_score_text}
                          </span>
                          <span className="badge badge-warn" style={{ fontSize: 10.5 }}>
                            {reasonLabel}
                          </span>
                        </div>
                        <div className="mono text-muted" style={{ fontSize: 11, whiteSpace: "nowrap" }}>
                          {rem.last_change_24h_pct !== null && `${fmtPct(rem.last_change_24h_pct)} · `}
                          {fmtHm(rem.removed_at_utc) || "-"}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16, minWidth: 0 }}>
          {activeCandidate ? (
            <>
              <div className="card">
                <div className="section-title">
                  <span>
                    {activeCandidate.symbol} · {activeCandidate.name}
                  </span>
                  <div className="actions-row">
                    <span className="mono" style={{ fontSize: 11.5, color: "var(--mute)" }}>
                      {t("K线源:", "Source:")} {candleSource}
                    </span>
                    {onOpenCoinHub && (
                      <button
                        className="btn btn-sm"
                        onClick={() => onOpenCoinHub(activeCandidate.symbol)}
                      >
                        {t("单币体检", "Coin Hub")}
                      </button>
                    )}
                    <button
                      className="btn btn-sm"
                      onClick={() => onJumpToTa(activeCandidate.symbol)}
                    >
                      {t("打开技术面研究", "Open TA Lab")}
                    </button>
                  </div>
                </div>

                {candleLoading ? (
                  <div style={{ height: 320, display: "flex", alignItems: "center", justifyContent: "center", color: "var(--mute)" }}>
                    {t("加载 1h K线中...", "Loading 1h candles...")}
                  </div>
                ) : (
                  <CandleChart
                    candles={candles}
                    priceLines={chartPriceLines}
                    height={320}
                  />
                )}
              </div>

              <div className="card">
                <div className="section-title">
                  <span>
                    <TermTip termId="ross_veto" showIcon>
                      {t("Ross 5 条打分 & 8 条三态否决", "Ross 5-Factor Score & 8 Tri-State Vetoes")}
                    </TermTip>
                  </span>
                  <span className="badge badge-neutral">
                    {localizeDataQuality(locale, activeCandidate.data_quality)}
                  </span>
                </div>

                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8, marginBottom: 14 }}>
                  {activeCandidate.conditions.map((cond) => {
                    const localCond = localizeScannerCondition(locale, cond);
                    return (
                    <div
                      key={cond.key}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 6,
                        border: "1px solid var(--line)",
                        background: "var(--canvas)",
                      }}
                    >
                      <div style={{ fontSize: 11.5, color: "var(--mute)" }}>{localCond.label}</div>
                      <div className="mono" style={{ fontWeight: 600, fontSize: 13 }}>
                        {cond.passed ? "✓" : "✗"}{" "}
                        {cond.raw_value === null ? "-" : cond.raw_value.toFixed(2)}
                      </div>
                      <div style={{ fontSize: 11, color: "var(--mute)" }}>{localCond.threshold_text}</div>
                    </div>
                    );
                  })}
                </div>

                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>{t("规则", "Rule")}</th>
                        <th>{t("状态", "Status")}</th>
                        <th>{t("说明", "Detail")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activeCandidate.veto.map((v) => (
                        <tr key={v.code}>
                          <td className="mono" style={{ fontSize: 12 }}>{v.code}</td>
                          <td>
                            <span
                              className={
                                v.status === "triggered"
                                  ? activeCandidate.advisory_veto_codes.includes(v.code)
                                    ? "badge badge-warn"
                                    : "badge badge-danger"
                                  : v.status === "passed"
                                    ? "badge badge-ok"
                                    : "badge badge-neutral"
                              }
                            >
                              {v.status === "triggered"
                                ? activeCandidate.advisory_veto_codes.includes(v.code)
                                  ? t("观察", "WARN")
                                  : t("否决", "VETO")
                                : v.status === "passed"
                                  ? t("通过", "PASS")
                                  : t("未知", "UNK")}
                            </span>
                          </td>
                          <td style={{ fontSize: 12.5, color: "var(--body)" }}>
                            {localizeVetoDetail(locale, v.detail)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="card">
                <div className="section-title">
                  <span>{t("风险预算分批入场计划", "Risk-Budgeted Entry Plan")}</span>
                  {customPlan && (
                    <span className="badge badge-blue">
                      {t("约束：", "Binding: ")}{localizeBinding(locale, customPlan.binding)}
                    </span>
                  )}
                </div>

                <div className="actions-row" style={{ marginBottom: 12 }}>
                  <label style={{ fontSize: 12 }}>
                    {t("净值($)", "Equity ($)")}
                    <input
                      className="input mono"
                      style={{ width: 92, marginLeft: 6 }}
                      type="number"
                      value={equityUsd}
                      onChange={(e) => setEquityUsd(Number(e.target.value) || 10000)}
                    />
                  </label>
                  <label style={{ fontSize: 12 }}>
                    {t("风险(%)", "Risk (%)")}
                    <input
                      className="input mono"
                      style={{ width: 68, marginLeft: 6 }}
                      type="number"
                      step="0.1"
                      value={riskPct}
                      onChange={(e) => setRiskPct(Number(e.target.value) || 0.5)}
                    />
                  </label>
                  <label style={{ fontSize: 12 }}>
                    {t("止损(%)", "Stop (%)")}
                    <input
                      className="input mono"
                      style={{ width: 68, marginLeft: 6 }}
                      type="number"
                      step="0.5"
                      value={stopPct}
                      onChange={(e) => setStopPct(Number(e.target.value) || 8)}
                    />
                  </label>
                </div>

                {customPlan && (
                  <>
                    <div className="table-wrap" style={{ marginBottom: 12 }}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>{t("档位", "Tranche")}</th>
                            <th>{t("触发价", "Trigger")}</th>
                            <th>{t("计划金额", "Notional")}</th>
                            <th>{t("数量", "Qty")}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {customPlan.tranches.map((tr) => (
                            <tr key={tr.label}>
                              <td>{localizeTrancheLabel(locale, tr.label)}</td>
                              <td className="num">{fmtPrice(tr.price)}</td>
                              <td className="num">{fmtUsd(tr.notional_usd)}</td>
                              <td className="num">{tr.quantity.toFixed(4)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
                      <div style={{ fontSize: 12.5, color: "var(--body)" }}>
                        <ShieldCheck size={14} style={{ verticalAlign: "middle", marginRight: 4 }} />
                        {t("总名义", "Notional")} {fmtUsd(customPlan.notional_usd)} · {t("止损", "Stop")} {fmtPrice(customPlan.stop_price)} · {t("最大风险", "Max Risk")} {fmtUsd(customPlan.risk_usd)}
                      </div>
                      <button
                        className="btn btn-primary"
                        disabled={customPlan.notional_usd <= 0}
                        onClick={handleSendToPaper}
                      >
                        <Send size={14} />
                        {t("发送到模拟盘", "Send to Paper")}
                      </button>
                    </div>
                  </>
                )}

                {orderNotice && (
                  <div className="banner banner-info" style={{ marginTop: 12, marginBottom: 0 }}>
                    {orderNotice}
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="card" style={{ color: "var(--mute)", textAlign: "center", padding: 48 }}>
              {t("请从左侧列表选择一个候选币查看详情与 K 线", "Select a candidate on the left to inspect charts and vetoes")}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
