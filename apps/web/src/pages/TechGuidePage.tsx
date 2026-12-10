import {
  ArrowRight,
  BookOpen,
  Calculator,
  GraduationCap,
  Search,
  Sparkles,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { TechTermVisual } from "../components/TechTermVisual";
import { type TermCategory, type TermId } from "../data/techGlossary";
import { getLocalizedCategories, getLocalizedTerms } from "../data/techGlossaryEn";
import { useI18n } from "../i18n";

interface TechGuidePageProps {
  initialTerm?: string | null;
  onNavigate: (route: string, options?: { term?: string }) => void;
}

function badgeClassForTone(tone: "ok" | "warn" | "danger" | "neutral"): string {
  switch (tone) {
    case "ok":
      return "badge badge-ok";
    case "warn":
      return "badge badge-warn";
    case "danger":
      return "badge badge-danger";
    default:
      return "badge badge-neutral";
  }
}

export function TechGuidePage({ initialTerm = null, onNavigate }: TechGuidePageProps) {
  const { locale, t } = useI18n();
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<TermCategory | "all">("all");
  const [highlightId, setHighlightId] = useState<string | null>(initialTerm);

  const categories = useMemo(() => getLocalizedCategories(locale), [locale]);
  const allTerms = useMemo(() => getLocalizedTerms(locale), [locale]);
  const categoryLabelMap = useMemo(
    () =>
      categories.reduce(
        (acc, item) => {
          acc[item.id] = item.label;
          return acc;
        },
        {} as Record<TermCategory, string>,
      ),
    [categories],
  );

  useEffect(() => {
    if (!initialTerm) {
      setHighlightId(null);
      return;
    }
    setQuery("");
    setCategory("all");
    setHighlightId(initialTerm);
    const scrollTimer = window.setTimeout(() => {
      const el = document.getElementById(`term-${initialTerm}`);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }, 60);
    const fadeTimer = window.setTimeout(() => {
      setHighlightId((cur) => (cur === initialTerm ? null : cur));
    }, 3200);
    return () => {
      window.clearTimeout(scrollTimer);
      window.clearTimeout(fadeTimer);
    };
  }, [initialTerm]);

  const filteredTerms = useMemo(() => {
    const q = query.trim().toLowerCase();
    return allTerms.filter((term) => {
      if (category !== "all" && term.category !== category) return false;
      if (!q) return true;
      return (
        term.title.toLowerCase().includes(q) ||
        term.enTitle.toLowerCase().includes(q) ||
        term.shortLabel.toLowerCase().includes(q) ||
        term.oneLiner.toLowerCase().includes(q) ||
        term.formula.toLowerCase().includes(q) ||
        term.tags.some((tg) => tg.toLowerCase().includes(q))
      );
    });
  }, [allTerms, category, query]);

  function jumpToTerm(id: TermId) {
    setQuery("");
    setCategory("all");
    setHighlightId(id);
    window.setTimeout(() => {
      const el = document.getElementById(`term-${id}`);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }, 30);
  }

  return (
    <div>
      {/* Unified Help Center Top Switcher */}
      <div className="help-topbar">
        <div className="help-switcher" role="tablist" aria-label={t("帮助中心子模块", "Help Center Tabs")}>
          <button
            type="button"
            className="help-switch-btn"
            onClick={() => onNavigate("/guide")}
          >
            <BookOpen size={14} />
            {t("操作指南", "User Guide")}
          </button>
          <button
            type="button"
            className="help-switch-btn active"
            onClick={() => onNavigate("/tech-guide")}
          >
            <GraduationCap size={14} />
            {t("技术指南", "Tech Glossary")}
          </button>
        </div>
        <span className="text-muted mono" style={{ fontSize: 11.5 }}>
          {t("帮助中心 · 指标 / 术语 / 量化公式百科", "Help Center · Indicators, Terms & Formulas")} ({allTerms.length})
        </span>
      </div>

      {/* Hero */}
      <section className="card guide-hero" style={{ marginBottom: 16 }}>
        <div className="guide-hero-inner">
          <div>
            <div className="page-eyebrow">HELP CENTER · TECHNICAL GLOSSARY</div>
            <h1 className="page-title" style={{ marginTop: 4 }}>
              {t("技术指南：指标含义、量化公式与实战实例", "Technical Glossary: Metrics, Formulas & Examples")}
            </h1>
            <p className="page-desc" style={{ maxWidth: 680 }}>
              {t(
                "用白话、交互试算与动画图解讲清楚 CryptoMe 每一项指标的来龙去脉。所有业务页面带虚线下划线的指标名称，支持鼠标悬停速览，点击即可直达此处对应卡片。",
                "Clear explanations, interactive sliders, and animated diagrams for every metric in CryptoMe. Hover any underlined metric anywhere in the app to preview, or click to jump directly to its full card here.",
              )}
            </p>
            <div className="actions-row" style={{ marginTop: 12 }}>
              <span className="badge badge-ok">
                <Sparkles size={11} />
                {t("20 个核心术语与公式", "20 Core Metrics & Formulas")}
              </span>
              <span className="badge badge-blue">
                <Calculator size={11} />
                {t("含交互参数试算器", "Interactive Calculators")}
              </span>
              <span className="badge badge-neutral">
                {t("悬停速览 + 点击深链直达", "Hover Preview + Deep Link")}
              </span>
            </div>
          </div>
          <div className="actions-row">
            <button className="btn" onClick={() => onNavigate("/guide")}>
              <BookOpen size={14} />
              {t("返回操作指南", "User Guide")}
            </button>
            <button className="btn btn-primary" onClick={() => onNavigate("/overview")}>
              {t("去市场总览体验", "Go to Overview")}
              <ArrowRight size={14} />
            </button>
          </div>
        </div>
      </section>

      {/* Filter & Search Bar */}
      <section className="card" style={{ marginBottom: 16 }}>
        <div className="tech-filter-bar">
          <div className="tech-search-wrap">
            <Search size={14} className="tech-search-icon" />
            <input
              type="text"
              className="input tech-search-input"
              placeholder={t(
                "搜索指标、术语或公式，例如：Sharpe、OI、资金费率、RVOL50、1R...",
                "Search metrics or formulas, e.g. Sharpe, OI, Funding, RVOL50, 1R...",
              )}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            {query && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setQuery("")}
              >
                {t("清空", "Clear")}
              </button>
            )}
          </div>

          <div className="pill-tabs">
            <button
              type="button"
              className={category === "all" ? "pill-tab active" : "pill-tab"}
              onClick={() => setCategory("all")}
            >
              {t("全部", "All")} ({allTerms.length})
            </button>
            {categories.map((cat) => {
              const count = allTerms.filter((item) => item.category === cat.id).length;
              return (
                <button
                  key={cat.id}
                  type="button"
                  className={category === cat.id ? "pill-tab active" : "pill-tab"}
                  onClick={() => setCategory(cat.id)}
                  title={cat.desc}
                >
                  {cat.label} ({count})
                </button>
              );
            })}
          </div>
        </div>

        {/* Quick Index Chips */}
        <div className="tech-chip-index">
          {filteredTerms.map((term) => (
            <button
              key={term.id}
              type="button"
              className={highlightId === term.id ? "pill-tab active" : "pill-tab"}
              onClick={() => jumpToTerm(term.id)}
            >
              {term.shortLabel}
            </button>
          ))}
        </div>
      </section>

      {/* Term Cards Grid */}
      {filteredTerms.length === 0 ? (
        <div className="empty-state card">
          {t(
            `未找到与「${query}」匹配的术语或公式，请尝试搜索中文关键词或英文缩写。`,
            `No terms matching "${query}". Try another keyword or symbol.`,
          )}
        </div>
      ) : (
        <section className="tech-grid">
          {filteredTerms.map((term) => (
            <article
              key={term.id}
              id={`term-${term.id}`}
              className={`card tech-card ${highlightId === term.id ? "tech-card-highlight" : ""}`}
            >
              <div className="tech-card-head">
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <h2 className="tech-card-title">{term.title}</h2>
                    <span className="badge badge-neutral">
                      {categoryLabelMap[term.category]}
                    </span>
                  </div>
                  <div className="mono text-muted" style={{ fontSize: 11.5, marginTop: 2 }}>
                    {term.enTitle}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => onNavigate(term.relatedRoute)}
                  title={t(`跳转至 ${term.relatedRouteLabel}`, `Open ${term.relatedRouteLabel}`)}
                >
                  {term.relatedRouteLabel}
                  <ArrowRight size={12} />
                </button>
              </div>

              <p className="tech-card-desc">{term.oneLiner}</p>

              {/* Formula & Variables */}
              <div className="tech-formula-box">
                <div className="tech-formula-code mono">{term.formula}</div>
                <div className="tech-var-list">
                  {term.formulaVars.map((v) => (
                    <div key={v.sym} className="tech-var-item">
                      <code className="mono">{v.sym}</code>
                      <span>{v.desc}</span>
                    </div>
                  ))}
                </div>
              </div>

              {/* Graphic / Animation / Interactive Calculator */}
              <TechTermVisual termId={term.id} />

              {/* Practical Numerical Example */}
              <div className="tech-example-box">
                <div className="tech-example-title">{term.example.title}</div>
                <div className="tech-example-calc mono">{term.example.calc}</div>
                <div className="tech-example-takeaway">{term.example.takeaway}</div>
              </div>

              {/* Interpretation Thresholds */}
              <div className="tech-rules-list">
                {term.rules.map((r) => (
                  <div key={r.range} className="tech-rule-item">
                    <span className={`${badgeClassForTone(r.tone)} mono`}>{r.range}</span>
                    <span className="tech-rule-text">{r.meaning}</span>
                  </div>
                ))}
              </div>
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
