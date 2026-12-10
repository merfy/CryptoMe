import { ArrowRight, HelpCircle, X } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import type { TermId } from "../data/techGlossary";
import { getLocalizedCategories, getLocalizedTerm } from "../data/techGlossaryEn";
import { useI18n } from "../i18n";

interface GlossaryContextValue {
  openTerm: (termId: TermId) => void;
}

const GlossaryContext = createContext<GlossaryContextValue>({
  openTerm: (termId) => {
    window.location.hash = `/tech-guide?term=${encodeURIComponent(termId)}`;
  },
});

export function GlossaryProvider({
  onOpenTerm,
  children,
}: {
  onOpenTerm: (termId: TermId) => void;
  children: ReactNode;
}) {
  return (
    <GlossaryContext.Provider value={{ openTerm: onOpenTerm }}>
      {children}
    </GlossaryContext.Provider>
  );
}

interface TermTipProps {
  termId: TermId;
  children?: ReactNode;
  showIcon?: boolean;
  className?: string;
}

function ruleDotClass(tone: "ok" | "warn" | "danger" | "neutral"): string {
  switch (tone) {
    case "ok":
      return "term-dot-ok";
    case "warn":
      return "term-dot-warn";
    case "danger":
      return "term-dot-danger";
    default:
      return "term-dot-neutral";
  }
}

export function TermTip({ termId, children, showIcon = false, className = "" }: TermTipProps) {
  const { locale, t } = useI18n();
  const { openTerm } = useContext(GlossaryContext);
  const term = getLocalizedTerm(termId, locale);
  const categoryLabel =
    getLocalizedCategories(locale).find((c) => c.id === term.category)?.label ?? term.category;
  const triggerRef = useRef<HTMLSpanElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const openTimerRef = useRef<number | null>(null);
  const closeTimerRef = useRef<number | null>(null);

  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number; placedAbove: boolean }>({
    top: 0,
    left: 0,
    placedAbove: false,
  });

  const clearTimers = useCallback(() => {
    if (openTimerRef.current !== null) {
      window.clearTimeout(openTimerRef.current);
      openTimerRef.current = null;
    }
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const updatePosition = useCallback(() => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const width = Math.min(340, window.innerWidth - 24);
    const spaceBelow = window.innerHeight - rect.bottom;
    const placedAbove = spaceBelow < 245 && rect.top > 245;
    const top = placedAbove ? Math.max(12, rect.top - 8) : Math.min(window.innerHeight - 16, rect.bottom + 8);
    const desiredLeft = rect.left + rect.width / 2 - width / 2;
    const left = Math.max(12, Math.min(window.innerWidth - width - 12, desiredLeft));
    setPos({ top, left, placedAbove });
  }, []);

  const showNow = useCallback(() => {
    clearTimers();
    updatePosition();
    setOpen(true);
  }, [clearTimers, updatePosition]);

  const scheduleOpen = useCallback(() => {
    clearTimers();
    openTimerRef.current = window.setTimeout(() => {
      updatePosition();
      setOpen(true);
    }, 120);
  }, [clearTimers, updatePosition]);

  const scheduleClose = useCallback(() => {
    if (pinned) return;
    clearTimers();
    closeTimerRef.current = window.setTimeout(() => {
      setOpen(false);
    }, 180);
  }, [clearTimers, pinned]);

  useEffect(() => clearTimers, [clearTimers]);

  useEffect(() => {
    if (!open) return;
    updatePosition();
    const onScrollOrResize = () => updatePosition();
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node | null;
      if (
        target &&
        !triggerRef.current?.contains(target) &&
        !popoverRef.current?.contains(target)
      ) {
        setPinned(false);
        setOpen(false);
      }
    };
    const onKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        setPinned(false);
        setOpen(false);
      }
    };
    window.addEventListener("scroll", onScrollOrResize, true);
    window.addEventListener("resize", onScrollOrResize);
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("scroll", onScrollOrResize, true);
      window.removeEventListener("resize", onScrollOrResize);
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, updatePosition]);

  function handleClick(e: MouseEvent<HTMLSpanElement>) {
    e.stopPropagation();
    if (e.metaKey || e.ctrlKey) {
      setPinned(false);
      setOpen(false);
      openTerm(termId);
      return;
    }
    if (open && pinned) {
      setPinned(false);
      setOpen(false);
    } else {
      showNow();
      setPinned(true);
    }
  }

  function handleKeyDown(e: KeyboardEvent<HTMLSpanElement>) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      e.stopPropagation();
      if (open && pinned) {
        setPinned(false);
        setOpen(false);
      } else {
        showNow();
        setPinned(true);
      }
    }
  }

  return (
    <>
      <span
        ref={triggerRef}
        role="button"
        tabIndex={0}
        className={`term-tip-trigger ${className}`.trim()}
        onMouseEnter={scheduleOpen}
        onMouseLeave={scheduleClose}
        onClick={handleClick}
        onKeyDown={handleKeyDown}
        aria-expanded={open}
        title={t("悬停速览，点击锁定或跳转技术指南", "Hover to preview, click to pin or jump to glossary")}
      >
        <span>{children ?? term.shortLabel}</span>
        {showIcon && <HelpCircle size={11} className="term-tip-icon" aria-hidden="true" />}
      </span>

      {open &&
        createPortal(
          <div
            ref={popoverRef}
            className={`term-popover ${pos.placedAbove ? "term-popover-above" : ""}`}
            style={{ top: pos.top, left: pos.left }}
            role="dialog"
            aria-label={t(`${term.title} 术语解释`, `${term.title} definition`)}
            onMouseEnter={clearTimers}
            onMouseLeave={scheduleClose}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="term-popover-head">
              <div style={{ minWidth: 0 }}>
                <div className="term-popover-title">{term.title}</div>
                <div className="term-popover-sub mono">
                  {categoryLabel} · {term.enTitle}
                </div>
              </div>
              <button
                type="button"
                className="term-popover-close"
                onClick={(e) => {
                  e.stopPropagation();
                  setPinned(false);
                  setOpen(false);
                }}
                aria-label={t("关闭解释卡片", "Close")}
              >
                <X size={13} />
              </button>
            </div>

            <p className="term-popover-desc">{term.oneLiner}</p>

            <div className="term-popover-formula mono">{term.formula}</div>

            {term.rules.length > 0 && (
              <div className="term-popover-rules">
                {term.rules.slice(0, 2).map((rule) => (
                  <div key={rule.range} className="term-popover-rule-row">
                    <span className={`term-dot ${ruleDotClass(rule.tone)}`} />
                    <strong className="mono">{rule.range}</strong>
                    <span>{rule.meaning}</span>
                  </div>
                ))}
              </div>
            )}

            <div className="term-popover-foot">
              <button
                type="button"
                className="btn btn-sm btn-primary"
                style={{ width: "100%" }}
                onClick={(e) => {
                  e.stopPropagation();
                  setPinned(false);
                  setOpen(false);
                  openTerm(termId);
                }}
              >
                {t("查看图文动画与实例", "View diagrams & interactive example")}
                <ArrowRight size={13} />
              </button>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
