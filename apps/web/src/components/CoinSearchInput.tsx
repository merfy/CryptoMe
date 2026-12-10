import { ArrowRight, Search, Star } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { SymbolSearchItem } from "../types";
import { fmtPct, fmtPrice, fmtUsd } from "../utils/format";

interface CoinSearchInputProps {
  watchedSymbols: Set<string>;
  onToggleWatch: (symbol: string) => void;
  onOpenCoinHub: (symbol: string) => void;
  placeholder?: string;
}

export function CoinSearchInput({
  watchedSymbols,
  onToggleWatch,
  onOpenCoinHub,
  placeholder,
}: CoinSearchInputProps) {
  const { t } = useI18n();
  const effectivePlaceholder =
    placeholder ??
    t(
      "搜索币种添加到自选或体检（如 SOL、PEPE、SUI）...",
      "Search coin to watchlist or analyze (e.g. SOL, PEPE, SUI)...",
    );
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<SymbolSearchItem[]>([]);
  const [loading, setLoading] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => {
      setLoading(true);
      api
        .searchSymbols(query, 12)
        .then((res) => setItems(res.items || []))
        .catch(() => setItems([]))
        .finally(() => setLoading(false));
    }, 200);
    return () => window.clearTimeout(timer);
  }, [query, open]);

  return (
    <div ref={wrapRef} className="search-wrap">
      <div className="search-input-box">
        <Search size={14} className="text-muted" />
        <input
          className="search-input"
          value={query}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          placeholder={effectivePlaceholder}
        />
      </div>

      {open && (
        <div className="search-dropdown">
          {loading && items.length === 0 ? (
            <div className="search-empty">{t("搜索交易对中...", "Searching pairs...")}</div>
          ) : items.length === 0 ? (
            <div className="search-empty">{t("未找到匹配的 USDT 交易对", "No matching USDT pair")}</div>
          ) : (
            items.map((item) => {
              const watched = watchedSymbols.has(item.symbol);
              return (
                <div key={item.symbol} className="search-option">
                  <button
                    type="button"
                    className="search-option-main"
                    onClick={() => {
                      setOpen(false);
                      onOpenCoinHub(item.symbol);
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <strong className="mono">{item.base_asset}</strong>
                      <span className="text-muted mono" style={{ fontSize: 11.5 }}>
                        {item.symbol}
                      </span>
                      {item.has_perp && (
                        <span className="badge badge-blue" style={{ fontSize: 10 }}>
                          {t("永续", "Perp")}
                        </span>
                      )}
                    </div>
                    <div className="mono" style={{ display: "flex", gap: 10, fontSize: 12 }}>
                      <span>{item.price !== null ? `$${fmtPrice(item.price)}` : "-"}</span>
                      <span
                        className={
                          (item.change_24h_pct ?? 0) >= 0 ? "text-pos" : "text-neg"
                        }
                      >
                        {fmtPct(item.change_24h_pct)}
                      </span>
                      <span className="text-muted">{fmtUsd(item.quote_volume_24h_usd)}</span>
                    </div>
                  </button>

                  <div className="actions-row" style={{ flexShrink: 0 }}>
                    <button
                      type="button"
                      className={watched ? "btn btn-sm btn-primary" : "btn btn-sm"}
                      onClick={() => onToggleWatch(item.symbol)}
                      title={watched ? t("移出关注", "Remove") : t("加入关注", "Watchlist")}
                    >
                      <Star size={12} fill={watched ? "currentColor" : "none"} />
                      {watched ? t("已关注", "Saved") : t("关注", "Watch")}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setOpen(false);
                        onOpenCoinHub(item.symbol);
                      }}
                      title={t("进入全模块量化体检", "Open Coin Hub")}
                    >
                      {t("体检", "Hub")}
                      <ArrowRight size={12} />
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
