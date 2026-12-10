import { ChevronDown, Search, Star } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useI18n } from "../i18n";

const POPULAR_SYMBOLS = [
  "BTCUSDT",
  "ETHUSDT",
  "SOLUSDT",
  "BNBUSDT",
  "XRPUSDT",
  "DOGEUSDT",
  "SUIUSDT",
  "AVAXUSDT",
];

interface SymbolPickerProps {
  value: string;
  symbols: string[];
  watchedSymbols?: Set<string>;
  onChange: (symbol: string) => void;
  compact?: boolean;
}

function formatAsset(symbol: string): { base: string; quote: string } {
  if (symbol.endsWith("USDT") && symbol.length > 4) {
    return { base: symbol.slice(0, -4), quote: "USDT" };
  }
  return { base: symbol, quote: "" };
}

export function SymbolPicker({
  value,
  symbols,
  watchedSymbols,
  onChange,
  compact = false,
}: SymbolPickerProps) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [highlightIdx, setHighlightIdx] = useState(0);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const normalizedValue = value.trim().toUpperCase() || "BTCUSDT";

  const allSymbols = useMemo(() => {
    const seen = new Set<string>();
    const merged: string[] = [];
    const baseList = symbols.length > 0 ? symbols : POPULAR_SYMBOLS;
    for (const s of baseList) {
      const norm = s.trim().toUpperCase();
      if (norm && !seen.has(norm)) {
        seen.add(norm);
        merged.push(norm);
      }
    }
    if (!seen.has(normalizedValue)) {
      merged.unshift(normalizedValue);
    }
    return merged;
  }, [symbols, normalizedValue]);

  const watchedList = useMemo(() => {
    if (!watchedSymbols || watchedSymbols.size === 0) return [];
    return Array.from(watchedSymbols)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
  }, [watchedSymbols]);

  const popularList = useMemo(() => {
    const set = new Set(allSymbols);
    return POPULAR_SYMBOLS.filter((s) => set.has(s));
  }, [allSymbols]);

  const trimmedQuery = query.trim().toUpperCase();

  const filteredSymbols = useMemo(() => {
    if (!trimmedQuery) return allSymbols;
    const prefixMatches: string[] = [];
    const substringMatches: string[] = [];
    for (const sym of allSymbols) {
      const { base } = formatAsset(sym);
      if (base.startsWith(trimmedQuery) || sym.startsWith(trimmedQuery)) {
        prefixMatches.push(sym);
      } else if (base.includes(trimmedQuery) || sym.includes(trimmedQuery)) {
        substringMatches.push(sym);
      }
    }
    return [...prefixMatches, ...substringMatches];
  }, [allSymbols, trimmedQuery]);

  const customCandidate = useMemo(() => {
    const clean = trimmedQuery.replace(/[^A-Z0-9]/g, "");
    if (clean.length < 2) return null;
    const sym = clean.endsWith("USDT") ? clean : `${clean}USDT`;
    if (filteredSymbols.includes(sym)) return null;
    return sym;
  }, [filteredSymbols, trimmedQuery]);

  useEffect(() => {
    if (!open) return;
    setHighlightIdx(0);
    const focusTimer = window.setTimeout(() => inputRef.current?.focus(), 20);
    const onPointerDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      window.clearTimeout(focusTimer);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [open]);

  useEffect(() => {
    setHighlightIdx(0);
  }, [trimmedQuery]);

  function selectSymbol(sym: string) {
    setOpen(false);
    setQuery("");
    if (sym !== normalizedValue) {
      onChange(sym);
    }
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (filteredSymbols.length > 0) {
        setHighlightIdx((i) => (i + 1) % filteredSymbols.length);
      }
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (filteredSymbols.length > 0) {
        setHighlightIdx((i) => (i - 1 + filteredSymbols.length) % filteredSymbols.length);
      }
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (filteredSymbols.length > 0) {
        selectSymbol(filteredSymbols[Math.min(highlightIdx, filteredSymbols.length - 1)]);
      } else if (customCandidate) {
        selectSymbol(customCandidate);
      }
    }
  }

  const { base: activeBase, quote: activeQuote } = formatAsset(normalizedValue);
  const isWatchedActive = Boolean(watchedSymbols?.has(normalizedValue));

  function renderChip(sym: string, keyPrefix: string, highlightPos?: number) {
    const { base, quote } = formatAsset(sym);
    const isActive = sym === normalizedValue;
    const isHl = highlightPos !== undefined && highlightPos === highlightIdx;
    const isWatched = Boolean(watchedSymbols?.has(sym));
    return (
      <button
        key={`${keyPrefix}-${sym}`}
        type="button"
        className={`symbol-chip mono ${isActive ? "active" : ""} ${isHl ? "highlighted" : ""}`.trim()}
        onClick={() => selectSymbol(sym)}
        title={sym}
      >
        <span className="symbol-chip-name">
          {isWatched && <Star size={10} fill="currentColor" className="symbol-chip-star" />}
          <strong>{base}</strong>
          {quote && <span className="symbol-chip-quote">/{quote}</span>}
        </span>
      </button>
    );
  }

  return (
    <div ref={wrapRef} className="symbol-picker">
      <button
        type="button"
        className={`symbol-picker-trigger ${compact ? "compact" : ""}`.trim()}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="listbox"
      >
        <Search size={13} className="text-muted" />
        <span className="mono symbol-picker-value">
          {isWatchedActive && (
            <Star size={11} fill="currentColor" className="symbol-chip-star" />
          )}
          <strong>{activeBase}</strong>
          {activeQuote && <span className="symbol-chip-quote">/{activeQuote}</span>}
        </span>
        <ChevronDown size={13} className="text-muted" />
      </button>

      {open && (
        <div className="symbol-picker-popover" role="listbox" aria-label={t("选择研究币种", "Select symbol")}>
          <div className="symbol-picker-search">
            <Search size={13} className="text-muted" />
            <input
              ref={inputRef}
              type="text"
              className="search-input mono"
              placeholder={t("搜索币种，如 SOL、SUI、LINK...", "Search symbol, e.g. SOL, SUI...")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={handleKeyDown}
            />
            {query && (
              <button
                type="button"
                className="btn btn-sm"
                style={{ height: 22, padding: "0 6px", fontSize: 11 }}
                onClick={() => setQuery("")}
              >
                {t("清除", "Clear")}
              </button>
            )}
          </div>

          <div className="symbol-picker-body">
            {trimmedQuery ? (
              <>
                <div className="symbol-picker-section-label">
                  {t("搜索结果", "Results")} ({filteredSymbols.length})
                </div>
                {filteredSymbols.length > 0 ? (
                  <div className="symbol-picker-grid">
                    {filteredSymbols.slice(0, 48).map((sym, idx) => renderChip(sym, "flt", idx))}
                  </div>
                ) : (
                  <div className="text-muted" style={{ fontSize: 12, padding: "6px 2px" }}>
                    {t(`本地归档暂无「${trimmedQuery}」`, `No local archive for "${trimmedQuery}"`)}
                  </div>
                )}
                {customCandidate && (
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    style={{ width: "100%", marginTop: 8 }}
                    onClick={() => selectSymbol(customCandidate)}
                  >
                    {t(`尝试实时拉取并分析 ${customCandidate}`, `Fetch & analyze ${customCandidate}`)}
                  </button>
                )}
              </>
            ) : (
              <>
                {watchedList.length > 0 && (
                  <div style={{ marginBottom: 10 }}>
                    <div className="symbol-picker-section-label">
                      {t("我的自选", "Watchlist")} ({watchedList.length})
                    </div>
                    <div className="symbol-picker-grid">
                      {watchedList.map((sym) => renderChip(sym, "wl"))}
                    </div>
                  </div>
                )}

                {popularList.length > 0 && (
                  <div style={{ marginBottom: 10 }}>
                    <div className="symbol-picker-section-label">{t("主流热门", "Popular")}</div>
                    <div className="symbol-picker-grid">
                      {popularList.map((sym) => renderChip(sym, "pop"))}
                    </div>
                  </div>
                )}

                <div>
                  <div className="symbol-picker-section-label">
                    {t("全部本地日线归档", "All Local Daily Archives")} ({allSymbols.length})
                  </div>
                  <div className="symbol-picker-grid symbol-picker-scroll">
                    {allSymbols.map((sym) => renderChip(sym, "all"))}
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
