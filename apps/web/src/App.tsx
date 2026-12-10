import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { AppShell } from "./components/AppShell";
import { AuthModal } from "./components/AuthModal";
import { GlossaryProvider } from "./components/TermTip";
import { useLiveUpdates } from "./hooks/useLiveUpdates";
import { CoinHubPage } from "./pages/CoinHubPage";
import { FundingCarryPage } from "./pages/FundingCarryPage";
import { GuidePage } from "./pages/GuidePage";
import { InsightsPage } from "./pages/InsightsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { PaperTradingPage } from "./pages/PaperTradingPage";
import { ScannerPage } from "./pages/ScannerPage";
import { PORTFOLIO_STRATEGY_IDS, StrategyLabPage } from "./pages/StrategyLabPage";
import { TechGuidePage } from "./pages/TechGuidePage";
import type {
  AuthProviderInfo,
  AuthUser,
  PaperAccountSummary,
  ResearchProject,
  SystemConfigResponse,
  WatchlistResponse,
} from "./types";

const KNOWN_ROUTES = new Set([
  "/overview",
  "/guide",
  "/tech-guide",
  "/insights",
  "/scanner",
  "/lab",
  "/funding-carry",
  "/paper",
]);
const GUEST_WL_KEY = "cryptome_guest_watchlist";

function readGuestWatchlist(): string[] | null {
  try {
    const raw = window.localStorage.getItem(GUEST_WL_KEY);
    if (raw === null) return null;
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.map((s) => String(s).trim().toUpperCase()).filter(Boolean)
      : [];
  } catch {
    return null;
  }
}

function writeGuestWatchlist(symbols: string[]) {
  try {
    window.localStorage.setItem(GUEST_WL_KEY, JSON.stringify(symbols));
  } catch {
    // ignore storage errors
  }
}

function clearGuestWatchlist() {
  try {
    window.localStorage.removeItem(GUEST_WL_KEY);
  } catch {
    // ignore
  }
}
const DEFAULT_SINGLE_STRATEGY = "donchian_v01";

const LEGACY_PATH_TO_STRATEGY: Record<string, string> = {
  "/ta": "donchian_v01",
  "/tsmom": "tsmom_ensemble_v1",
  "/xs-momentum": "xs_momentum_v1",
};

const LEGACY_TAB_TO_STRATEGY: Record<string, string> = {
  single: "donchian_v01",
  tsmom: "tsmom_ensemble_v1",
  xs: "xs_momentum_v1",
};

function resolveLabStrategy(params: URLSearchParams, fallbackStrategy: string): string {
  const strategyParam = params.get("strategy")?.trim();
  if (strategyParam) {
    return strategyParam;
  }
  const tabParam = params.get("tab")?.trim();
  if (tabParam && tabParam in LEGACY_TAB_TO_STRATEGY) {
    return LEGACY_TAB_TO_STRATEGY[tabParam];
  }
  return fallbackStrategy;
}

function parseHashState(): {
  route: string;
  strategy: string;
  symbol: string | null;
  coinSymbol: string;
  techTerm: string | null;
} {
  const rawHash = window.location.hash.replace(/^#/, "");
  const [hashPath, query = ""] = rawHash.split("?");
  const params = new URLSearchParams(query);
  const symbolParam = params.get("symbol");
  const symbol = symbolParam ? symbolParam.trim().toUpperCase() : null;
  const techTermParam = params.get("term");
  const techTerm = techTermParam ? techTermParam.trim() : null;

  if (hashPath.startsWith("/coin/")) {
    const coin = hashPath.slice(6).trim().toUpperCase() || "BTCUSDT";
    return { route: "/coin", strategy: DEFAULT_SINGLE_STRATEGY, symbol, coinSymbol: coin, techTerm: null };
  }

  if (hashPath in LEGACY_PATH_TO_STRATEGY) {
    return {
      route: "/lab",
      strategy: resolveLabStrategy(params, LEGACY_PATH_TO_STRATEGY[hashPath]),
      symbol,
      coinSymbol: "BTCUSDT",
      techTerm: null,
    };
  }
  if (KNOWN_ROUTES.has(hashPath)) {
    return {
      route: hashPath,
      strategy: resolveLabStrategy(params, DEFAULT_SINGLE_STRATEGY),
      symbol,
      coinSymbol: "BTCUSDT",
      techTerm: hashPath === "/tech-guide" ? techTerm : null,
    };
  }

  const path = window.location.pathname;
  if (path.startsWith("/coin/")) {
    const coin = path.slice(6).trim().toUpperCase() || "BTCUSDT";
    return { route: "/coin", strategy: DEFAULT_SINGLE_STRATEGY, symbol, coinSymbol: coin, techTerm: null };
  }
  if (path in LEGACY_PATH_TO_STRATEGY) {
    return {
      route: "/lab",
      strategy: resolveLabStrategy(params, LEGACY_PATH_TO_STRATEGY[path]),
      symbol,
      coinSymbol: "BTCUSDT",
      techTerm: null,
    };
  }
  if (KNOWN_ROUTES.has(path)) {
    return {
      route: path,
      strategy: resolveLabStrategy(params, DEFAULT_SINGLE_STRATEGY),
      symbol,
      coinSymbol: "BTCUSDT",
      techTerm: path === "/tech-guide" ? techTerm : null,
    };
  }
  return { route: "/overview", strategy: DEFAULT_SINGLE_STRATEGY, symbol, coinSymbol: "BTCUSDT", techTerm: null };
}

function buildLabHash(strategyId: string, symbol: string | null): string {
  const params = new URLSearchParams();
  params.set("strategy", strategyId);
  if (symbol) {
    params.set("symbol", symbol);
  }
  return `/lab?${params.toString()}`;
}

export function App() {
  const initialState = parseHashState();
  const [projects, setProjects] = useState<ResearchProject[]>([]);
  const [activeRoute, setActiveRoute] = useState<string>(initialState.route);
  const [labStrategy, setLabStrategy] = useState<string>(initialState.strategy);
  const [collapsed, setCollapsed] = useState(false);
  const [paperSummary, setPaperSummary] = useState<PaperAccountSummary | null>(null);
  const [taSymbol, setTaSymbol] = useState<string | null>(initialState.symbol);
  const [sysConfig, setSysConfig] = useState<SystemConfigResponse | null>(null);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [authProviders, setAuthProviders] = useState<AuthProviderInfo[]>([]);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [coinSymbol, setCoinSymbol] = useState<string>(initialState.coinSymbol);
  const [techTerm, setTechTerm] = useState<string | null>(initialState.techTerm);
  const [watchlist, setWatchlist] = useState<WatchlistResponse | null>(null);
  const liveUpdates = useLiveUpdates();

  async function refreshWatchlist(overrideUser?: AuthUser | null, overridePublic?: boolean) {
    const activeUser = overrideUser !== undefined ? overrideUser : authUser;
    const isPublic = overridePublic !== undefined ? overridePublic : Boolean(sysConfig?.public_mode);
    try {
      if (isPublic && !activeUser) {
        const guest = readGuestWatchlist();
        if (guest === null) {
          setWatchlist(await api.getWatchlist(true));
        } else if (guest.length === 0) {
          setWatchlist({
            authenticated: false,
            local_mode: false,
            is_default_preview: false,
            is_guest_local: true,
            max_items: 20,
            items: [],
          });
        } else {
          setWatchlist(await api.getWatchlist(true, guest));
        }
        return;
      }
      const wl = await api.getWatchlist(true);
      setWatchlist(wl);
    } catch {
      // ignore transient watchlist load errors
    }
  }

  async function refreshPaper() {
    try {
      const summary = await api.getPaperSummary();
      setPaperSummary(summary);
    } catch {
      setPaperSummary(null);
    }
  }

  async function refreshAuthAndConfig() {
    const [meRes, provRes, cfgRes] = await Promise.allSettled([
      api.getAuthMe(),
      api.getAuthProviders(),
      api.getSystemConfig(),
    ]);
    let nextUser = authUser;
    let nextPublic = Boolean(sysConfig?.public_mode);
    if (meRes.status === "fulfilled") {
      nextUser = meRes.value.user;
      setAuthUser(nextUser);
    }
    if (provRes.status === "fulfilled") {
      setAuthProviders(provRes.value.providers);
    }
    if (cfgRes.status === "fulfilled") {
      nextPublic = Boolean(cfgRes.value.public_mode);
      setSysConfig(cfgRes.value);
    }
    await refreshWatchlist(nextUser, nextPublic);
  }

  useEffect(() => {
    api
      .getProjects()
      .then((res) => setProjects(res.projects))
      .catch(() => setProjects([]));
    void refreshAuthAndConfig();
    void refreshPaper();
  }, []);

  async function handleLogout() {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setAuthUser(null);
    await refreshAuthAndConfig();
    await refreshPaper();
  }

  useEffect(() => {
    const onHashChange = () => {
      const next = parseHashState();
      setActiveRoute(next.route);
      setLabStrategy(next.strategy);
      setTechTerm(next.techTerm);
      if (next.route === "/coin") {
        setCoinSymbol(next.coinSymbol);
      }
      if (next.symbol) {
        setTaSymbol(next.symbol);
      }
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  function navigate(route: string, options?: { strategy?: string; symbol?: string; term?: string }) {
    if (route.startsWith("/coin/")) {
      const sym = route.slice(6).trim().toUpperCase() || "BTCUSDT";
      setCoinSymbol(sym);
      setActiveRoute("/coin");
      window.location.hash = `/coin/${sym}`;
      return;
    }
    if (route in LEGACY_PATH_TO_STRATEGY) {
      const targetStrategy = options?.strategy ?? LEGACY_PATH_TO_STRATEGY[route];
      const sym = options?.symbol ? options.symbol.trim().toUpperCase() : taSymbol;
      setActiveRoute("/lab");
      setLabStrategy(targetStrategy);
      if (options?.symbol && sym) {
        setTaSymbol(sym);
      }
      window.location.hash = buildLabHash(targetStrategy, sym);
      return;
    }

    const [routePath, routeQuery = ""] = route.split("?");
    setActiveRoute(routePath);
    if (routePath === "/lab") {
      const qp = new URLSearchParams(routeQuery);
      const targetStrategy = options?.strategy ?? qp.get("strategy") ?? labStrategy;
      const sym = options?.symbol
        ? options.symbol.trim().toUpperCase()
        : (qp.get("symbol")?.trim().toUpperCase() ?? taSymbol);
      setLabStrategy(targetStrategy);
      if ((options?.symbol || qp.get("symbol")) && sym) {
        setTaSymbol(sym);
      }
      window.location.hash = buildLabHash(targetStrategy, sym);
    } else if (routePath === "/tech-guide") {
      const nextTerm = options?.term ?? (new URLSearchParams(routeQuery).get("term") || null);
      setTechTerm(nextTerm);
      window.location.hash = nextTerm
        ? `/tech-guide?term=${encodeURIComponent(nextTerm)}`
        : "/tech-guide";
    } else {
      window.location.hash = route;
    }
  }

  function handleJumpToTa(symbol: string) {
    const targetStrategy = PORTFOLIO_STRATEGY_IDS.has(labStrategy)
      ? DEFAULT_SINGLE_STRATEGY
      : labStrategy;
    navigate("/lab", { strategy: targetStrategy, symbol });
  }

  function handleOpenCoinHub(symbol: string) {
    const sym = symbol.trim().toUpperCase();
    if (!sym) return;
    setCoinSymbol(sym);
    setActiveRoute("/coin");
    window.location.hash = `/coin/${sym}`;
  }

  const watchedSymbols = useMemo(() => {
    if (!watchlist || watchlist.is_default_preview) return new Set<string>();
    return new Set(watchlist.items.map((item) => item.symbol));
  }, [watchlist]);

  async function handleToggleWatch(symbol: string) {
    const sym = symbol.trim().toUpperCase();
    if (!sym) return;
    if (sysConfig?.public_mode && !authUser) {
      const current = readGuestWatchlist() ?? [];
      const exists = current.includes(sym);
      const next = exists
        ? current.filter((s) => s !== sym)
        : current.length < 20
          ? [...current, sym]
          : current;
      writeGuestWatchlist(next);
      await refreshWatchlist(null, true);
      return;
    }
    try {
      if (watchedSymbols.has(sym)) {
        await api.removeWatchlist(sym);
      } else {
        await api.addWatchlist(sym);
      }
      await refreshWatchlist();
    } catch {
      // ignore
    }
  }

  const capabilities = sysConfig?.capabilities ?? {
    can_trigger_scan: true,
    can_sync_funding: true,
    can_force_refresh: true,
  };
  const scannerIntervalSec =
    sysConfig?.jobs.find((j) => j.name === "momentum_scan")?.interval_sec ?? 900;
  const overviewVersion = liveUpdates.topics.overview?.version ?? 0;
  const newsVersion = liveUpdates.topics.news?.version ?? 0;
  const scannerVersion = liveUpdates.topics.scanner?.version ?? 0;
  const fundingVersion = liveUpdates.topics.funding_carry?.version ?? 0;
  const watchlistDataVersion = liveUpdates.topics.watchlist_data?.version ?? 0;

  const prevWlVerRef = useRef(watchlistDataVersion);
  useEffect(() => {
    if (watchlistDataVersion > 0 && watchlistDataVersion !== prevWlVerRef.current) {
      prevWlVerRef.current = watchlistDataVersion;
      void refreshWatchlist();
    }
  }, [watchlistDataVersion]);

  return (
    <GlossaryProvider onOpenTerm={(termId) => navigate("/tech-guide", { term: termId })}>
      <AppShell
        projects={projects}
        activeRoute={activeRoute}
        onNavigate={navigate}
        collapsed={collapsed}
        onToggleCollapsed={() => setCollapsed((v) => !v)}
        paperStopped={Boolean(paperSummary?.stopped)}
        openPositionsCount={paperSummary?.open_positions_count ?? 0}
        liveConnected={liveUpdates.connected}
        publicMode={Boolean(sysConfig?.public_mode)}
        lastEventAt={liveUpdates.lastEventAt}
        user={authUser}
        onOpenAuth={() => setAuthModalOpen(true)}
        onLogout={() => void handleLogout()}
      >
        {activeRoute === "/overview" && (
          <OverviewPage
            onNavigate={navigate}
            onJumpToTa={handleJumpToTa}
            overviewVersion={overviewVersion}
            newsVersion={newsVersion}
            canForceRefresh={capabilities.can_force_refresh}
            liveConnected={liveUpdates.connected}
            watchlist={watchlist}
            watchedSymbols={watchedSymbols}
            onToggleWatch={(sym) => void handleToggleWatch(sym)}
            onOpenCoinHub={handleOpenCoinHub}
            publicMode={Boolean(sysConfig?.public_mode)}
            authUser={authUser}
            onOpenAuth={() => setAuthModalOpen(true)}
          />
        )}
        {activeRoute === "/guide" && (
          <GuidePage onNavigate={navigate} onOpenCoinHub={handleOpenCoinHub} />
        )}
        {activeRoute === "/tech-guide" && (
          <TechGuidePage initialTerm={techTerm} onNavigate={navigate} />
        )}
        {activeRoute === "/insights" && (
          <InsightsPage
            watchedSymbols={watchedSymbols}
            onOpenCoinHub={handleOpenCoinHub}
            user={authUser}
            publicMode={Boolean(sysConfig?.public_mode)}
            onOpenAuth={() => setAuthModalOpen(true)}
          />
        )}
        {activeRoute === "/coin" && (
          <CoinHubPage
            symbol={coinSymbol}
            watchedSymbols={watchedSymbols}
            onToggleWatch={(sym) => void handleToggleWatch(sym)}
            onBackOverview={() => navigate("/overview")}
            onJumpToTa={handleJumpToTa}
            watchlistDataVersion={watchlistDataVersion}
          />
        )}
        {activeRoute === "/scanner" && (
          <ScannerPage
            openPositionsCount={paperSummary?.open_positions_count ?? 0}
            onPaperUpdated={() => void refreshPaper()}
            onJumpToTa={handleJumpToTa}
            scannerVersion={scannerVersion}
            scannerIntervalSec={scannerIntervalSec}
            watchedSymbols={watchedSymbols}
            onToggleWatch={(sym) => void handleToggleWatch(sym)}
            onOpenCoinHub={handleOpenCoinHub}
          />
        )}
        {activeRoute === "/lab" && (
          <StrategyLabPage
            projects={projects}
            activeStrategy={labStrategy}
            initialSymbol={taSymbol}
            watchedSymbols={watchedSymbols}
            onStrategyChange={(nextStrategy) => {
              setLabStrategy(nextStrategy);
              window.location.hash = buildLabHash(nextStrategy, taSymbol);
            }}
            onSymbolChange={(sym) => {
              const nextSym = sym.trim().toUpperCase();
              setTaSymbol(nextSym);
              window.location.hash = buildLabHash(labStrategy, nextSym);
            }}
            onPaperUpdated={() => void refreshPaper()}
          />
        )}
        {activeRoute === "/funding-carry" && (
          <FundingCarryPage
            fundingVersion={fundingVersion}
            canSyncFunding={capabilities.can_sync_funding}
            watchedSymbols={watchedSymbols}
            onToggleWatch={(sym) => void handleToggleWatch(sym)}
            onOpenCoinHub={handleOpenCoinHub}
          />
        )}
        {activeRoute === "/paper" && (
          <PaperTradingPage
            summary={paperSummary}
            onRefresh={refreshPaper}
            user={authUser}
            publicMode={Boolean(sysConfig?.public_mode)}
            onOpenAuth={() => setAuthModalOpen(true)}
          />
        )}
      </AppShell>
      <AuthModal
        open={authModalOpen}
        onClose={() => setAuthModalOpen(false)}
        providers={authProviders}
        onAuthenticated={async (u) => {
          setAuthUser(u);
          const guest = readGuestWatchlist();
          if (guest && guest.length > 0) {
            await Promise.allSettled(guest.map((s) => api.addWatchlist(s)));
            clearGuestWatchlist();
          }
          await refreshAuthAndConfig();
          await refreshPaper();
        }}
      />
    </GlossaryProvider>
  );
}
export default App;
