export interface StrategyGate {
  name: string;
  passed: boolean;
  detail: string;
}

export interface StrategyMeta {
  id: string;
  name: string;
  version: string;
  status: "research_failed" | "research_active" | "paper_ready" | "live_ready";
  summary: string;
  validation_passed: boolean | null;
  gates: StrategyGate[];
}

export interface ResearchProject {
  id: string;
  title: string;
  subtitle: string;
  category: string;
  description: string;
  status: StrategyMeta["status"];
  route_prefix: string;
  ui_path: string;
  order: number;
  ui_mode?: "standalone" | "strategy_lab";
  lab_kind?: "single_coin" | "portfolio" | null;
  strategies: StrategyMeta[];
}

export interface CandlePoint {
  time: number;
  open_time_ms: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  quote_volume: number;
}

export interface ConditionResult {
  key: string;
  label: string;
  raw_value: number | null;
  threshold_text: string;
  passed: boolean;
}

export interface VetoHit {
  code: string;
  status: "triggered" | "passed" | "unknown";
  detail: string;
}

export interface Tranche {
  label: string;
  price: number;
  notional_usd: number;
  quantity: number;
}

export interface EntryPlan {
  symbol: string;
  base_price: number;
  average_entry: number;
  stop_price: number;
  risk_usd: number;
  notional_usd: number;
  binding: string;
  tranches: Tranche[];
  notes: string[];
}

export interface CandidateDelta {
  streak_runs: number;
  first_seen_utc: string | null;
  first_seen_price: number | null;
  since_entry_pct: number | null;
  is_new_run: boolean;
  is_new_1h: boolean;
  rank_delta: number | null;
  prev_score_text: string | null;
  tier_change: "upgraded" | "downgraded" | null;
}

export interface ScanRunDiff {
  has_change: boolean;
  unchanged_streak_runs: number;
  unchanged_since_utc: string | null;
  added: string[];
  removed: string[];
  upgraded: string[];
  downgraded: string[];
  prev_stamp: string | null;
}

export interface RemovedCandidate {
  symbol: string;
  name: string;
  last_tier: string | null;
  last_score_text: string;
  last_price: number | null;
  last_change_24h_pct: number | null;
  removed_at_utc: string | null;
  last_blocking_veto_codes: string[];
  reason_code: "vetoed" | "momentum_faded" | "dropped_screen" | string;
}

export interface ScannerCandidate {
  symbol: string;
  asset: string;
  name: string;
  coingecko_id: string | null;
  price: number;
  change_24h_pct: number | null;
  rvol50: number | null;
  market_cap_usd: number | null;
  quote_volume_24h_usd: number | null;
  btc_change_24h_pct: number | null;
  rel_strength_pp: number | null;
  conditions: ConditionResult[];
  score: number;
  tier: string | null;
  data_quality: string;
  veto: VetoHit[];
  distribution_signals: string[];
  oi_change_24h_pct: number | null;
  funding_8h_pct: number | null;
  oi_notional_usd: number | null;
  score_text: string;
  blocking_veto_codes: string[];
  advisory_veto_codes: string[];
  unknown_veto_codes: string[];
  passed_all_veto: boolean;
  entry_plan: EntryPlan | null;
  delta?: CandidateDelta;
}

export interface ScanSnapshot {
  empty: boolean;
  scanned_symbols?: number;
  prescreened_skipped?: number;
  full_computed?: number;
  end_utc?: string | null;
  scan_started_utc?: string;
  rvol_basis?: string;
  duration_seconds?: number | null;
  btc_change_24h_pct?: number | null;
  excluded_tokenized?: string[];
  errors?: Record<string, string>;
  counts: {
    scanned: number;
    full_computed: number;
    prescreened_skipped: number;
    strong: number;
    watch: number;
    data_issue: number;
    excluded_tokenized: number;
  };
  candidates: ScannerCandidate[];
  summary_line: string;
  health_warning: string | null;
  no_data: boolean;
  source_file?: string | null;
  diff?: ScanRunDiff;
  recently_removed?: RemovedCandidate[];
}

export interface HistoryItem {
  stamp: string;
  end_utc: string | null;
  scan_started_utc: string;
  scanned_symbols: number;
  full_computed: number;
  strong_count: number;
  watch_count: number;
  data_issue_count: number;
  btc_change_24h_pct: number | null;
  duration_seconds: number | null;
  no_data: boolean;
  strong_symbols?: string[];
  watch_symbols?: string[];
  has_change?: boolean;
  added_count?: number;
  removed_count?: number;
  upgraded_count?: number;
  downgraded_count?: number;
  added_symbols?: string[];
  removed_symbols?: string[];
  upgraded_symbols?: string[];
  downgraded_symbols?: string[];
}

export interface ScanJobStatus {
  running: boolean;
  started_at: string | null;
  finished_at: string | null;
  last_error: string | null;
  last_summary: Record<string, number> | null;
}

export interface OverlayLine {
  name: string;
  color: string;
  data: { time: number; value: number }[];
}

export interface OverlayPriceLine {
  label: string;
  price: number;
  color: string;
}

export interface TaAnalysisResult {
  symbol: string;
  strategy: StrategyMeta;
  as_of_ms: number;
  bar_count: number;
  regime: {
    state: string;
    tradable: boolean;
    ma_long: number | null;
    slope_pct: number | null;
    rs_vs_btc_pp: number | null;
    reasons: string[];
  };
  signal: {
    triggered: boolean;
    entry_price: number | null;
    stop_price: number | null;
    stop_distance_pct: number | null;
    donchian_upper: number | null;
    atr: number | null;
    veto_codes: string[];
    notes: string[];
  };
  plan: {
    symbol: string;
    entry_price: number;
    stop_price: number;
    stop_distance_pct: number;
    risk_usd: number;
    notional_usd: number;
    quantity: number;
    binding: string;
    notes: string[];
  } | null;
  overlays: {
    lines: OverlayLine[];
    price_lines: OverlayPriceLine[];
  };
}

export interface ReplayTrade {
  symbol: string;
  entry_time: number;
  exit_time: number;
  entry_price: number;
  exit_price: number;
  r_multiple: number;
  exit_reason: string;
  holding_days: number;
}

export interface ReplayResponse {
  strategy: StrategyMeta;
  symbols: string[];
  start_date: string | null;
  summary: {
    trades: number;
    wins: number;
    win_rate_pct: number;
    expectancy_r: number;
    profit_factor: number | null;
    net_return_pct: number;
    max_drawdown_pct: number;
  };
  trades: ReplayTrade[];
}

export interface PaperPosition {
  id: number;
  symbol: string;
  side: string;
  quantity: number;
  entry_price: number;
  current_price: number;
  stop_price: number | null;
  notional_usd: number;
  unrealized_pnl_usd: number;
  source_project: string;
  strategy_id: string;
  opened_at: string;
  notes: string;
}

export interface PaperTrade {
  id: number;
  symbol: string;
  side: string;
  quantity: number;
  entry_price: number;
  exit_price: number;
  realized_pnl_usd: number;
  fee_usd: number;
  r_multiple: number | null;
  source_project: string;
  strategy_id: string;
  opened_at: string;
  closed_at: string;
  close_reason: string;
}

export interface PaperAccountSummary {
  initial_equity_usd: number;
  cash_usd: number;
  equity_usd: number;
  realized_pnl_usd: number;
  unrealized_pnl_usd: number;
  daily_realized_pnl_usd: number;
  open_positions_count: number;
  open_risk_usd: number;
  stopped: boolean;
  live_unlocked: boolean;
  positions: PaperPosition[];
  guardrails: {
    max_positions: number;
    max_position_pct: number;
    max_daily_loss_pct: number;
    fee_pct: number;
    slippage_pct: number;
  };
}

export interface EquityPoint {
  timestamp: string;
  equity_usd: number;
  cash_usd: number;
  unrealized_pnl_usd: number;
}

export interface PortfolioMetrics {
  days: number;
  total_return_pct: number;
  cagr_pct: number;
  ann_vol_pct: number;
  sharpe: number;
  sortino: number;
  calmar: number;
  max_drawdown_pct: number;
  win_rate_pct: number;
  yearly_returns: Record<string, number>;
  cagr_ex_best_year_pct: number;
}

export interface ValidationFold {
  fold: number;
  start: string;
  end: string;
  return_pct: number;
  sharpe: number;
  max_drawdown_pct: number;
}

export interface StrategyValidationReport {
  strategy_id: string;
  evaluated_at: string;
  passed: boolean;
  status: StrategyMeta["status"];
  metrics: PortfolioMetrics;
  folds: ValidationFold[];
  gates: StrategyGate[];
  control?: {
    trials: number;
    mean_sharpe: number;
    p_value: number;
  };
  benchmarks?: {
    btc: PortfolioMetrics;
    ew: PortfolioMetrics;
  };
  benchmark_metrics?: PortfolioMetrics;
}

export interface TsmomSignalsResponse {
  as_of_date: string | null;
  universe_size?: number;
  total_weight_pct: number;
  cash_weight_pct?: number;
  positions: {
    symbol: string;
    close: number | null;
    score: number;
    ann_vol_pct: number;
    target_weight_pct: number;
    horizons: Record<string, boolean>;
  }[];
}

export interface PortfolioBacktestResponse {
  start_date: string;
  metrics: PortfolioMetrics;
  equity_curve: { time: number; value: number }[];
  benchmarks?: {
    btc: { time: number; value: number }[];
    ew: { time: number; value: number }[];
    btc_metrics: PortfolioMetrics;
    ew_metrics: PortfolioMetrics;
  };
  benchmark_curve?: { time: number; value: number }[];
  benchmark_metrics?: PortfolioMetrics;
  avg_daily_turnover_pct?: number;
  avg_weekly_turnover_pct?: number;
  avg_invested_pct?: number;
  trades_count?: number;
  avg_positions?: number;
}

export interface XsRankingsResponse {
  as_of_date: string | null;
  btc_regime: string;
  btc_throttle_pct: number;
  total_weight_pct?: number;
  rankings: {
    symbol: string;
    close: number | null;
    ret_7d_pct: number | null;
    ret_14d_pct: number | null;
    ret_30d_pct: number | null;
    daily_vol_pct: number;
    score: number;
    selected: boolean;
    target_weight_pct: number;
  }[];
}

export interface FundingOpportunitiesResponse {
  symbols_count: number;
  live_premium: boolean;
  opportunities: {
    symbol: string;
    records_count: number;
    as_of_utc: string;
    latest_rate_bps: number;
    latest_ann_pct: number;
    ann_3d_pct: number | null;
    ann_7d_pct: number | null;
    ann_30d_pct: number | null;
    basis_bps: number | null;
    mark_price: number | null;
    signal: string;
    crowding: string;
  }[];
}

export type ToneKind = "pos" | "neg" | "warn" | "neutral";

export interface RegimeFactor {
  key: string;
  label: string;
  score: number;
  tone: ToneKind;
  reading: string;
  detail: string;
}

export interface MarketRegime {
  score: number;
  max_score: number;
  code: string;
  label: string;
  tone: ToneKind;
  summary: string;
  action_hints: { text: string; route: string; route_label: string }[];
  factors: RegimeFactor[];
}

export interface CoinbasePremiumInfo {
  coinbase_price: number | null;
  binance_price: number | null;
  premium_pct: number | null;
  premium_bps: number | null;
  label: string;
  tone: ToneKind;
}

export interface MiniPricePoint {
  time: number;
  close: number;
  volume?: number;
}

export interface MiniChartAsset {
  symbol: string;
  asset: string;
  name: string;
  interval: string;
  price: number | null;
  change_24h_pct: number | null;
  change_7d_pct: number | null;
  high_24h: number | null;
  low_24h: number | null;
  funding_8h_pct: number | null;
  vs_sma50_pct: number | null;
  trend_label: string;
  trend_tone: ToneKind;
  coinbase_premium: CoinbasePremiumInfo;
  points: MiniPricePoint[];
}

export interface OiQuadrant {
  code: string;
  label: string;
  tone: ToneKind;
  meaning: string;
}

export interface CoreCoinOverview {
  symbol: string;
  asset: string;
  name: string;
  price: number | null;
  change_24h_pct: number | null;
  change_7d_pct: number | null;
  high_24h: number | null;
  low_24h: number | null;
  quote_volume_24h_usd: number | null;
  oi_usd: number | null;
  oi_change_24h_pct: number | null;
  oi_quadrant: OiQuadrant;
  funding_8h_pct: number | null;
  funding_interval_hours: number | null;
  basis_bps: number | null;
  trend_state: string;
  trend_label: string;
  trend_tone: ToneKind;
  vs_sma50_pct: number | null;
  vs_sma200_pct: number | null;
}

export interface DerivativeDetail {
  symbol: string;
  asset: string;
  price: number | null;
  change_24h_pct: number | null;
  oi_usd: number | null;
  oi_change_24h_pct: number | null;
  oi_quadrant: OiQuadrant;
  funding_8h_pct: number | null;
  basis_bps: number | null;
  global_long_account_pct?: number | null;
  global_short_account_pct?: number | null;
  global_account_ratio?: number | null;
  top_pos_long_pct?: number | null;
  top_pos_short_pct?: number | null;
  top_position_ratio?: number | null;
  top_account_ratio?: number | null;
  taker_buy_sell_ratio?: number | null;
  taker_buy_pct?: number | null;
  divergence: {
    label: string;
    tone: ToneKind;
    summary: string;
  };
  history?: { timestamp: number; top_position_ratio: number | null }[];
}

export interface MacroOverview {
  global: {
    total_market_cap_usd?: number | null;
    market_cap_change_24h_pct?: number | null;
    total_volume_24h_usd?: number | null;
    btc_dominance_pct?: number | null;
    eth_dominance_pct?: number | null;
    usdt_dominance_pct?: number | null;
  };
  fear_greed: {
    value: number | null;
    classification?: string | null;
    label_zh: string;
    yesterday?: number | null;
    last_week?: number | null;
    last_month?: number | null;
    history: { value: number; classification: string; timestamp: number }[];
  };
  stablecoins: {
    total_usd?: number | null;
    change_7d_usd?: number | null;
    change_7d_pct?: number | null;
    change_30d_usd?: number | null;
    change_30d_pct?: number | null;
    usdt_usd?: number | null;
    usdc_usd?: number | null;
  };
  altcoin_season: {
    index_30d: number | null;
    index_90d: number | null;
    sample_size_30d: number;
    sample_size_90d: number;
    label_zh: string;
    basis: string;
  };
  breadth: {
    total?: number;
    advancers?: number;
    decliners?: number;
    adv_ratio_pct?: number | null;
    strong_gainers_5pct?: number;
    sharp_losers_5pct?: number;
    median_change_24h_pct?: number | null;
  };
  cross_ratios: {
    eth_btc?: { price: number | null; change_24h_pct: number | null };
    sol_btc?: { price: number | null; change_24h_pct: number | null };
  };
  coinbase_premium: {
    btc: CoinbasePremiumInfo;
    eth: CoinbasePremiumInfo;
  };
}

export interface NewsItem {
  id: string;
  title: string;
  summary: string;
  url: string;
  source: string;
  lang: "zh" | "en";
  published_ts: number;
  published_at: string;
  category: string;
  category_label: string;
  important: boolean;
}

export interface OverviewNewsResponse {
  updated_at: string;
  sources_total: number;
  sources_ok: number;
  total: number;
  items: NewsItem[];
  degraded_sources?: string[];
}

export interface WorkbenchOverview {
  scanner: {
    available: boolean;
    as_of_utc: string | null;
    strong_count: number;
    watch_count: number;
    top_candidates: {
      symbol: string;
      tier: string | null;
      score: number | null;
      change_24h_pct: number | null;
      price: number | null;
    }[];
  };
  funding_carry: {
    available: boolean;
    symbols_count?: number;
    top_opportunities: {
      symbol: string;
      ann_7d_pct: number | null;
      latest_ann_pct: number | null;
      signal: string;
      crowding: string;
    }[];
  };
  paper: PaperAccountSummary | null;
}

export interface OverviewResponse {
  updated_at: string;
  stale: boolean;
  source_mode: string;
  degraded_sources: string[];
  regime: MarketRegime;
  mini_charts: MiniChartAsset[];
  macro: MacroOverview;
  core_coins: CoreCoinOverview[];
  derivatives: DerivativeDetail[];
  news: OverviewNewsResponse;
  workbench: WorkbenchOverview;
}

export interface TopicState {
  version: number;
  updated_at: string;
  meta: Record<string, unknown>;
}

export type TopicVersionMap = Record<string, TopicState>;

export interface SchedulerJobStatus {
  name: string;
  topic: string;
  interval_sec: number;
  running: boolean;
  run_count: number;
  last_status: string;
  last_finished_at: string | null;
  last_duration_ms: number | null;
  last_error: string | null;
  next_run_in_sec: number;
}

export interface SystemConfigResponse {
  public_mode: boolean;
  scheduler_enabled: boolean;
  scheduler_running: boolean;
  capabilities: {
    can_trigger_scan: boolean;
    can_sync_funding: boolean;
    can_force_refresh: boolean;
  };
  topics: TopicVersionMap;
  jobs: SchedulerJobStatus[];
}

export interface AuthUser {
  id: string;
  display_name: string;
  avatar_url: string | null;
  email: string | null;
  role: string;
  plan: string;
  providers: string[];
  created_at: string;
}

export interface AuthProviderInfo {
  id: "email_otp" | "google" | "github" | "wechat" | "dev_login";
  label: string;
  enabled: boolean;
  note: string;
}

export interface AuthMeResponse {
  authenticated: boolean;
  user: AuthUser | null;
  public_mode: boolean;
}

export interface EmailOtpRequestResponse {
  ok: boolean;
  sent: boolean;
  dev_preview_code?: string;
  message: string;
}

export interface SymbolSearchItem {
  symbol: string;
  base_asset: string;
  has_perp: boolean;
  price: number | null;
  change_24h_pct: number | null;
  quote_volume_24h_usd: number;
  has_local_klines: boolean;
}

export interface WatchlistQuoteItem {
  symbol: string;
  asset: string;
  note?: string;
  price: number | null;
  change_24h_pct: number | null;
  change_7d_pct: number | null;
  quote_volume_24h_usd: number | null;
  funding_8h_pct: number | null;
  basis_bps: number | null;
  trend_state: string;
  trend_label: string;
  trend_tone: ToneKind;
  vs_sma50_pct: number | null;
  scanner_hit: {
    tier: string | null;
    score_text: string;
    passed_all_veto: boolean;
  } | null;
  has_local_klines: boolean;
}

export interface WatchlistResponse {
  authenticated: boolean;
  local_mode: boolean;
  is_default_preview: boolean;
  is_guest_local?: boolean;
  max_items: number;
  items: WatchlistQuoteItem[];
}

export interface CoinHubResponse {
  meta: {
    symbol: string;
    asset: string;
    has_local_klines: boolean;
    has_perp: boolean;
    queued_for_sync: boolean;
    watched?: boolean;
    updated_at: string;
  };
  spot: {
    price: number | null;
    change_24h_pct: number | null;
    change_7d_pct: number | null;
    change_30d_pct: number | null;
    high_24h: number | null;
    low_24h: number | null;
    quote_volume_24h_usd: number | null;
    vs_btc_7d_pp: number | null;
    vs_btc_30d_pp: number | null;
    sma50: number | null;
    sma200: number | null;
    vs_sma50_pct: number | null;
    vs_sma200_pct: number | null;
    trend_state: string;
    trend_label: string;
    trend_tone: ToneKind;
    candles: CandlePoint[];
  };
  ta: {
    available: boolean;
    donchian: {
      signal: Record<string, unknown> | null;
      overlays: {
        lines: OverlayLine[];
        price_lines: OverlayPriceLine[];
      } | null;
      plan: EntryPlan | null;
    } | null;
    price_action: {
      signal: Record<string, unknown> | null;
      overlays: {
        lines: OverlayLine[];
        price_lines: OverlayPriceLine[];
      } | null;
    } | null;
  };
  scanner: {
    in_latest_candidates: boolean;
    as_of_utc: string | null;
    tier?: string | null;
    score?: number;
    score_text?: string;
    data_quality?: string;
    conditions?: ConditionResult[];
    veto?: VetoHit[];
    distribution_signals?: string[];
    quick_checks?: { label: string; passed: boolean; value_text: string }[];
  };
  derivatives: {
    has_perp: boolean;
    live_ratios_loaded?: boolean;
    funding_8h_pct: number | null;
    funding_ann_pct: number | null;
    basis_bps: number | null;
    oi_usd: number | null;
    oi_change_24h_pct: number | null;
    oi_quadrant: OiQuadrant;
    top_position_ratio: number | null;
    top_pos_long_pct: number | null;
    top_pos_short_pct: number | null;
    global_account_ratio: number | null;
    global_long_account_pct: number | null;
    global_short_account_pct: number | null;
    taker_buy_sell_ratio: number | null;
    taker_buy_pct: number | null;
    carry_opportunity: {
      ann_3d_pct: number | null;
      ann_7d_pct: number | null;
      ann_30d_pct: number | null;
      signal: string;
      crowding: string;
    } | null;
  };
  news: NewsItem[];
}

export interface HorizonSummary {
  count: number;
  win_rate_pct: number | null;
  avg_return_pct: number | null;
  median_return_pct: number | null;
}

export interface TrackRecordResponse {
  total_signals: number;
  snapshots_scanned: number;
  horizons: {
    "1d": HorizonSummary;
    "3d": HorizonSummary;
    "7d": HorizonSummary;
  };
  by_tier: Record<
    string,
    {
      total: number;
      "1d": HorizonSummary;
      "3d": HorizonSummary;
      "7d": HorizonSummary;
    }
  >;
  recent: {
    stamp: string;
    date: string;
    symbol: string;
    tier: string;
    score_text: string;
    entry_price: number;
    ret_1d_pct: number | null;
    ret_3d_pct: number | null;
    ret_7d_pct: number | null;
  }[];
}

export interface PortfolioCheckupResponse {
  available: boolean;
  reason: string | null;
  symbols: string[];
  missing_symbols: string[];
  days_evaluated: number;
  avg_correlation: number | null;
  risk_label: string;
  risk_tone: ToneKind;
  matrix: number[][];
  portfolio_metrics: PortfolioMetrics | null;
  btc_metrics: PortfolioMetrics | null;
  curve: { time: number; portfolio: number; btc: number }[];
}

export interface AlertSubscription {
  enabled: boolean;
  channel: "webhook" | "telegram";
  webhook_url: string;
  telegram_chat_id: string;
  daily_brief: boolean;
  funding_extreme_alert: boolean;
  scanner_hit_alert: boolean;
  updated_at: string | null;
}

export interface AlertSubscriptionResponse {
  authenticated: boolean;
  telegram_configured: boolean;
  subscription: AlertSubscription;
  preview_text: string;
}
