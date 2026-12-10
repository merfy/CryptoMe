import type {
  AlertSubscription,
  AlertSubscriptionResponse,
  AuthMeResponse,
  AuthProviderInfo,
  AuthUser,
  CandlePoint,
  CoinHubResponse,
  EmailOtpRequestResponse,
  EntryPlan,
  EquityPoint,
  FundingOpportunitiesResponse,
  HistoryItem,
  OverviewNewsResponse,
  OverviewResponse,
  PaperAccountSummary,
  PaperTrade,
  PortfolioBacktestResponse,
  PortfolioCheckupResponse,
  ReplayResponse,
  ResearchProject,
  ScanJobStatus,
  ScanSnapshot,
  StrategyMeta,
  StrategyValidationReport,
  SymbolSearchItem,
  SystemConfigResponse,
  TaAnalysisResult,
  TrackRecordResponse,
  TsmomSignalsResponse,
  WatchlistResponse,
  XsRankingsResponse,
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `HTTP ${resp.status}`);
  }
  return (await resp.json()) as T;
}

export const api = {
  getOverview: (opts?: { refresh?: boolean; live?: boolean }) => {
    const qs = new URLSearchParams();
    if (opts?.refresh) qs.set("refresh", "true");
    if (opts?.live === false) qs.set("live", "false");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<OverviewResponse>(`/api/overview${suffix}`);
  },

  getOverviewNews: (opts?: {
    refresh?: boolean;
    live?: boolean;
    lang?: "all" | "zh" | "en";
    important_only?: boolean;
    category?: string;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (opts?.refresh) qs.set("refresh", "true");
    if (opts?.live === false) qs.set("live", "false");
    if (opts?.lang) qs.set("lang", opts.lang);
    if (opts?.important_only) qs.set("important_only", "true");
    if (opts?.category && opts.category !== "all") qs.set("category", opts.category);
    if (opts?.limit) qs.set("limit", String(opts.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<OverviewNewsResponse>(`/api/overview/news${suffix}`);
  },

  getProjects: () => requestJson<{ projects: ResearchProject[] }>("/api/projects"),

  getSystemConfig: () => requestJson<SystemConfigResponse>("/api/system/config"),

  // Auth
  getAuthMe: () => requestJson<AuthMeResponse>("/api/auth/me"),
  getAuthProviders: () =>
    requestJson<{ public_mode: boolean; providers: AuthProviderInfo[] }>("/api/auth/providers"),
  requestEmailCode: (email: string, lang = "zh-CN") =>
    requestJson<EmailOtpRequestResponse>("/api/auth/email/request-code", {
      method: "POST",
      body: JSON.stringify({ email, lang }),
    }),
  verifyEmailCode: (email: string, code: string) =>
    requestJson<{ authenticated: boolean; user: AuthUser }>("/api/auth/email/verify-code", {
      method: "POST",
      body: JSON.stringify({ email, code }),
    }),
  devLogin: (displayName: string, email: string) =>
    requestJson<{ authenticated: boolean; user: AuthUser }>("/api/auth/dev-login", {
      method: "POST",
      body: JSON.stringify({ display_name: displayName, email }),
    }),
  logout: () =>
    requestJson<{ ok: boolean; authenticated: boolean }>("/api/auth/logout", {
      method: "POST",
    }),

  // Watchlist & Coin Hub
  searchSymbols: (q = "", limit = 15) =>
    requestJson<{ query: string; items: SymbolSearchItem[]; total: number }>(
      `/api/symbols/search?q=${encodeURIComponent(q)}&limit=${limit}`,
    ),
  getWatchlist: (live = true, symbols?: string[]) => {
    const qs = new URLSearchParams({ live: String(live) });
    if (symbols && symbols.length > 0) {
      qs.set("symbols", symbols.join(","));
    }
    return requestJson<WatchlistResponse>(`/api/watchlist?${qs.toString()}`);
  },
  addWatchlist: (symbol: string, note = "") =>
    requestJson<{ item: { symbol: string }; queued_for_sync: boolean; items_count: number }>(
      "/api/watchlist",
      {
        method: "POST",
        body: JSON.stringify({ symbol, note }),
      },
    ),
  removeWatchlist: (symbol: string) =>
    requestJson<{ removed: boolean; symbol: string }>(
      `/api/watchlist/${encodeURIComponent(symbol)}`,
      { method: "DELETE" },
    ),
  getCoinHub: (symbol: string, live = true) =>
    requestJson<CoinHubResponse>(
      `/api/coins/${encodeURIComponent(symbol)}/hub?live=${live}`,
    ),
  getCoinDerivatives: (symbol: string, live = true) =>
    requestJson<CoinHubResponse["derivatives"]>(
      `/api/coins/${encodeURIComponent(symbol)}/derivatives?live=${live}`,
    ),

  // Insights & Alerts
  getTrackRecord: (limit = 30) =>
    requestJson<TrackRecordResponse>(`/api/insights/track-record?limit=${limit}`),
  getPortfolioCheckup: (symbols: string[], days = 90) =>
    requestJson<PortfolioCheckupResponse>(
      `/api/insights/portfolio-checkup?symbols=${encodeURIComponent(symbols.join(","))}&days=${days}`,
    ),
  getAlertSubscription: () =>
    requestJson<AlertSubscriptionResponse>("/api/alerts/subscription"),
  saveAlertSubscription: (payload: Omit<AlertSubscription, "updated_at">) =>
    requestJson<{ subscription: AlertSubscription; preview_text: string }>(
      "/api/alerts/subscription",
      { method: "PUT", body: JSON.stringify(payload) },
    ),
  sendTestAlert: () =>
    requestJson<{ sent: boolean; detail: string; preview_text: string }>("/api/alerts/test", {
      method: "POST",
    }),

  getKlines: (symbol: string, interval = "1d", limit = 240, live = false) =>
    requestJson<{
      symbol: string;
      interval: string;
      source: string;
      count: number;
      candles: CandlePoint[];
    }>(`/api/market/klines/${encodeURIComponent(symbol)}?interval=${interval}&limit=${limit}&live=${live}`),

  // Momentum Scanner
  getScannerLatest: () => requestJson<ScanSnapshot>("/api/projects/momentum-scanner/latest"),
  getScannerHistory: (limit = 60) =>
    requestJson<{ items: HistoryItem[]; total: number }>(
      `/api/projects/momentum-scanner/history?limit=${limit}`,
    ),
  getScannerSnapshot: (stamp: string) =>
    requestJson<ScanSnapshot>(`/api/projects/momentum-scanner/history/${encodeURIComponent(stamp)}`),
  triggerScan: (payload?: { rvol_basis?: "day" | "hour"; no_futures?: boolean }) =>
    requestJson<{ started: boolean } & ScanJobStatus>("/api/projects/momentum-scanner/scan", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),
  getScanStatus: () => requestJson<ScanJobStatus>("/api/projects/momentum-scanner/scan/status"),
  getEntryPlan: (
    symbol: string,
    params: { price?: number; equity_usd?: number; risk_pct?: number; stop_pct?: number; open_positions?: number },
  ) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined) qs.set(k, String(v));
    });
    return requestJson<EntryPlan>(`/api/projects/momentum-scanner/plan/${encodeURIComponent(symbol)}?${qs.toString()}`);
  },

  // Single Coin TA
  getTaStrategies: () =>
    requestJson<{ items: StrategyMeta[]; research_note: string }>("/api/projects/single-coin-ta/strategies"),
  getTaSymbols: () => requestJson<{ symbols: string[]; total: number }>("/api/projects/single-coin-ta/symbols"),
  getTaSignals: () => requestJson<{ items: Record<string, unknown>[]; total: number }>("/api/projects/single-coin-ta/signals"),
  analyzeTa: (symbol: string, strategy = "donchian_v01", limit = 240, live = false) =>
    requestJson<TaAnalysisResult>(
      `/api/projects/single-coin-ta/analyze/${encodeURIComponent(symbol)}?strategy=${encodeURIComponent(strategy)}&limit=${limit}&live=${live}`,
    ),
  runTaReplay: (payload: { strategy: string; symbols?: string[]; start_date?: string }) =>
    requestJson<ReplayResponse>("/api/projects/single-coin-ta/replay", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Paper Trading
  getPaperSummary: () => requestJson<PaperAccountSummary>("/api/trading/paper/summary"),
  getPaperTrades: (limit = 100) =>
    requestJson<{ items: PaperTrade[]; total: number }>(`/api/trading/paper/trades?limit=${limit}`),
  getPaperEquity: (limit = 200) =>
    requestJson<{ items: EquityPoint[]; total: number }>(`/api/trading/paper/equity?limit=${limit}`),
  submitPaperOrder: (payload: {
    symbol: string;
    notional_usd: number;
    price?: number;
    stop_price?: number | null;
    source_project: string;
    strategy_id: string;
    notes?: string;
  }) =>
    requestJson<{ accepted: boolean; message: string; reasons: string[] }>("/api/trading/paper/orders", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  closePaperPosition: (positionId: number, exitPrice?: number) =>
    requestJson<{ summary: PaperAccountSummary }>(`/api/trading/paper/positions/${positionId}/close`, {
      method: "POST",
      body: JSON.stringify(exitPrice ? { exit_price: exitPrice } : {}),
    }),
  markToMarket: (allowNetwork = true) =>
    requestJson<{ closed_trades: PaperTrade[]; summary: PaperAccountSummary }>(
      "/api/trading/paper/mark-to-market",
      { method: "POST", body: JSON.stringify({ allow_network: allowNetwork }) },
    ),
  togglePaperStop: (stopped: boolean) =>
    requestJson<{ stopped: boolean; summary: PaperAccountSummary }>("/api/trading/paper/stop", {
      method: "POST",
      body: JSON.stringify({ stopped }),
    }),
  resetPaperAccount: (initialEquityUsd?: number) =>
    requestJson<{ summary: PaperAccountSummary }>("/api/trading/paper/reset", {
      method: "POST",
      body: JSON.stringify({ confirm: true, initial_equity_usd: initialEquityUsd }),
    }),

  // TSMOM Ensemble
  getTsmomSignals: (targetVol = 0.25) =>
    requestJson<TsmomSignalsResponse>(`/api/projects/tsmom-ensemble/signals?target_vol=${targetVol}`),
  runTsmomBacktest: (payload?: { start_date?: string; target_vol?: number }) =>
    requestJson<PortfolioBacktestResponse>("/api/projects/tsmom-ensemble/backtest", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),
  getTsmomValidation: () =>
    requestJson<StrategyValidationReport>("/api/projects/tsmom-ensemble/validation"),

  // Cross-Sectional Momentum
  getXsRankings: () => requestJson<XsRankingsResponse>("/api/projects/xs-momentum/rankings"),
  runXsBacktest: (payload?: { start_date?: string; rebalance_days?: number; top_k?: number }) =>
    requestJson<PortfolioBacktestResponse>("/api/projects/xs-momentum/backtest", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),
  getXsValidation: () =>
    requestJson<StrategyValidationReport>("/api/projects/xs-momentum/validation"),

  // Funding Carry
  getFundingOpportunities: (live = true) =>
    requestJson<FundingOpportunitiesResponse>(`/api/projects/funding-carry/opportunities?live=${live}`),
  syncFunding: () =>
    requestJson<{ synced: Record<string, number>; total_records: number }>(
      "/api/projects/funding-carry/sync",
      { method: "POST" },
    ),
  runFundingBacktest: (payload?: { start_date?: string; max_positions?: number }) =>
    requestJson<PortfolioBacktestResponse>("/api/projects/funding-carry/backtest", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),
  getFundingValidation: () =>
    requestJson<StrategyValidationReport>("/api/projects/funding-carry/validation"),
};
