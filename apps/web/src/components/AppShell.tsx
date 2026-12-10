import {
  Activity,
  BarChart3,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Compass,
  FlaskConical,
  Globe,
  GraduationCap,
  Info,
  LogIn,
  LogOut,
  Percent,
  ShieldAlert,
  Sparkles,
  User as UserIcon,
} from "lucide-react";
import type { ReactNode } from "react";
import { useI18n, type Locale } from "../i18n";
import { localizeProjectTitle } from "../i18n/domainLabels";
import type { AuthUser, ResearchProject } from "../types";
import { CryptoMeLogo } from "./CryptoMeLogo";

interface AppShellProps {
  projects: ResearchProject[];
  activeRoute: string;
  onNavigate: (route: string) => void;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  paperStopped: boolean;
  openPositionsCount: number;
  liveConnected?: boolean;
  publicMode?: boolean;
  lastEventAt?: string | null;
  user?: AuthUser | null;
  onOpenAuth?: () => void;
  onLogout?: () => void;
  children: ReactNode;
}

function projectIcon(id: string) {
  if (id === "momentum-scanner") return <BarChart3 size={16} />;
  if (id === "funding-carry") return <Percent size={16} />;
  return <Activity size={16} />;
}

export function AppShell({
  projects,
  activeRoute,
  onNavigate,
  collapsed,
  onToggleCollapsed,
  paperStopped,
  openPositionsCount,
  liveConnected = false,
  publicMode = false,
  lastEventAt = null,
  user = null,
  onOpenAuth,
  onLogout,
  children,
}: AppShellProps) {
  const { locale, setLocale, t } = useI18n();
  const shortLangLabel = locale === "zh-CN" ? "简" : locale === "zh-TW" ? "繁" : "EN";

  function cycleLocale() {
    const order: Locale[] = ["zh-CN", "zh-TW", "en"];
    setLocale(order[(order.indexOf(locale) + 1) % order.length]);
  }

  const standaloneProjects = [...projects]
    .filter((p) => p.ui_mode !== "strategy_lab")
    .sort((a, b) => a.order - b.order);
  const labProjects = projects.filter((p) => p.ui_mode === "strategy_lab");
  const labStrategiesCount = labProjects.reduce(
    (sum, proj) => sum + (proj.strategies?.length || 0),
    0,
  );

  return (
    <div className={collapsed ? "shell collapsed" : "shell"}>
      <aside className="sidebar">
        <div className="brand-bar">
          <CryptoMeLogo
            size={collapsed ? 26 : 30}
            showWordmark={!collapsed}
            onClick={() => onNavigate("/overview")}
            title={t("返回主页", "Back to Overview")}
          />
          {!collapsed && (
            <button
              className="btn btn-sm"
              onClick={onToggleCollapsed}
              title={t("收起侧栏", "Collapse sidebar")}
            >
              <ChevronLeft size={14} />
            </button>
          )}
        </div>
        {collapsed && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <button
              className="btn btn-sm"
              style={{ width: "100%" }}
              onClick={onToggleCollapsed}
              title={t("展开侧栏", "Expand sidebar")}
            >
              <ChevronRight size={14} />
            </button>
            <button
              className="btn btn-sm mono"
              style={{ width: "100%", fontSize: 11 }}
              onClick={cycleLocale}
              title={t("切换语言", "Switch language")}
            >
              {shortLangLabel}
            </button>
          </div>
        )}

        <nav style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div>
            {!collapsed && <div className="nav-group-label">{t("行情与机会", "Market & Ideas")}</div>}
            <div className="nav-list">
              <button
                className={activeRoute === "/overview" ? "nav-item active" : "nav-item"}
                onClick={() => onNavigate("/overview")}
                title={t("市场总览", "Market Overview")}
              >
                <span className="nav-item-main">
                  <Compass size={16} />
                  {!collapsed && <span className="nav-item-text">{t("市场总览", "Market Overview")}</span>}
                </span>
              </button>
              {standaloneProjects.map((proj) => {
                const active = activeRoute === proj.ui_path;
                const projTitle = localizeProjectTitle(locale, proj.id, proj.title);
                return (
                  <button
                    key={proj.id}
                    className={active ? "nav-item active" : "nav-item"}
                    onClick={() => onNavigate(proj.ui_path)}
                    title={projTitle}
                  >
                    <span className="nav-item-main">
                      {projectIcon(proj.id)}
                      {!collapsed && <span className="nav-item-text">{projTitle}</span>}
                    </span>
                    {!collapsed && proj.status === "research_failed" && (
                      <span className="badge badge-warn" style={{ fontSize: 10 }}>
                        {t("研究", "Lab")}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>

          <div>
            {!collapsed && <div className="nav-group-label">{t("研究与演练", "Research & Practice")}</div>}
            <div className="nav-list">
              {labProjects.length > 0 && (
                <button
                  className={activeRoute === "/lab" ? "nav-item active" : "nav-item"}
                  onClick={() => onNavigate("/lab")}
                  title={t("策略研究实验室", "Strategy Lab")}
                >
                  <span className="nav-item-main">
                    <FlaskConical size={16} />
                    {!collapsed && <span className="nav-item-text">{t("策略研究实验室", "Strategy Lab")}</span>}
                  </span>
                  {!collapsed && (
                    <span className="badge badge-neutral" style={{ fontSize: 10 }}>
                      {labStrategiesCount} {t("策略", "strats")}
                    </span>
                  )}
                </button>
              )}
              <button
                className={activeRoute === "/paper" ? "nav-item active" : "nav-item"}
                onClick={() => onNavigate("/paper")}
                title={t("模拟盘 & 风控", "Paper & Risk")}
              >
                <span className="nav-item-main">
                  <ShieldAlert size={16} />
                  {!collapsed && <span className="nav-item-text">{t("模拟盘 & 风控", "Paper & Risk")}</span>}
                </span>
                {!collapsed && (
                  <span className={paperStopped ? "badge badge-danger" : "badge badge-neutral"}>
                    {paperStopped ? "STOP" : `${openPositionsCount} ${t("仓", "pos")}`}
                  </span>
                )}
              </button>
              <button
                className={activeRoute === "/insights" ? "nav-item active" : "nav-item"}
                onClick={() => onNavigate("/insights")}
                title={t("复盘与工具", "Review & Tools")}
              >
                <span className="nav-item-main">
                  <Sparkles size={16} />
                  {!collapsed && <span className="nav-item-text">{t("复盘与工具", "Review & Tools")}</span>}
                </span>
              </button>
            </div>
          </div>

          <div>
            {!collapsed && <div className="nav-group-label">{t("帮助", "Help")}</div>}
            <div className="nav-list">
              <button
                className={activeRoute === "/guide" ? "nav-item active" : "nav-item"}
                onClick={() => onNavigate("/guide")}
                title={t("操作指南", "User Guide")}
              >
                <span className="nav-item-main">
                  <BookOpen size={16} />
                  {!collapsed && <span className="nav-item-text">{t("操作指南", "User Guide")}</span>}
                </span>
              </button>
              <button
                className={activeRoute === "/tech-guide" ? "nav-item active" : "nav-item"}
                onClick={() => onNavigate("/tech-guide")}
                title={t("技术指南", "Tech Glossary")}
              >
                <span className="nav-item-main">
                  <GraduationCap size={16} />
                  {!collapsed && <span className="nav-item-text">{t("技术指南", "Tech Glossary")}</span>}
                </span>
              </button>
            </div>
          </div>
        </nav>

        {!collapsed && (
          <div className="sidebar-footer">
            {user ? (
              <div className="user-pill-card">
                <div className="user-pill-info">
                  {user.avatar_url ? (
                    <img src={user.avatar_url} alt={user.display_name} className="user-avatar" />
                  ) : (
                    <span className="user-avatar-fallback">
                      <UserIcon size={13} />
                    </span>
                  )}
                  <div style={{ minWidth: 0 }}>
                    <div className="user-name-text">{user.display_name}</div>
                    <div className="mono text-muted" style={{ fontSize: 10.5 }}>
                      {user.providers.join(" · ") || t("已登录", "Signed in")}
                    </div>
                  </div>
                </div>
                {onLogout && (
                  <button className="btn btn-sm" onClick={onLogout} title={t("退出登录", "Sign out")}>
                    <LogOut size={12} />
                  </button>
                )}
              </div>
            ) : (
              onOpenAuth && (
                <button className="btn btn-sm btn-primary" style={{ width: "100%" }} onClick={onOpenAuth}>
                  <LogIn size={13} />
                  {t("登录 / 注册", "Sign In / Up")}
                </button>
              )
            )}
            <div className="lang-switcher" role="group" aria-label={t("切换语言", "Language")}>
              {(
                [
                  ["zh-CN", "简"],
                  ["zh-TW", "繁"],
                  ["en", "EN"],
                ] as [Locale, string][]
              ).map(([code, label]) => (
                <button
                  key={code}
                  type="button"
                  className={locale === code ? "lang-switch-btn active" : "lang-switch-btn"}
                  onClick={() => setLocale(code)}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="live-status-row">
              <span className={liveConnected ? "status-dot status-dot-live" : "status-dot status-dot-warn"} />
              <span>{liveConnected ? t("后台自动同步中", "Auto-sync active") : t("重连同步中", "Reconnecting...")}</span>
            </div>
            {lastEventAt && (
              <div className="mono" style={{ fontSize: 11 }}>
                {t("推送:", "Push:")}{" "}
                {new Date(lastEventAt).toLocaleTimeString(locale === "en" ? "en-US" : "zh-CN", {
                  hour12: false,
                })}
              </div>
            )}
            <div>{publicMode ? t("仅供学习研究 · 非投资建议", "Research only · Not financial advice") : t("实盘通道默认锁定 · 仅供研究", "Live execution locked · Research only")}</div>
            <div className="mono">{publicMode ? "CryptoMe Public" : "127.0.0.1 · Local Only"}</div>
          </div>
        )}
      </aside>

      <div className="main-wrap">
        <header className="mobile-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <CryptoMeLogo
              size={24}
              showWordmark
              compact
              onClick={() => onNavigate("/overview")}
              title={t("返回主页", "Back to Overview")}
            />
            <span className={liveConnected ? "status-dot status-dot-live" : "status-dot status-dot-warn"} />
          </div>
          <div className="actions-row">
            <button
              type="button"
              className="btn btn-sm mono"
              onClick={cycleLocale}
              title={t("切换语言", "Switch language")}
            >
              <Globe size={13} />
              {shortLangLabel}
            </button>
            <button
              className={
                activeRoute === "/guide" || activeRoute === "/tech-guide"
                  ? "btn btn-sm btn-primary"
                  : "btn btn-sm"
              }
              onClick={() => onNavigate("/guide")}
              title={t("帮助中心（操作指南 / 技术指南）", "Help Center")}
            >
              <BookOpen size={13} />
              {t("帮助", "Help")}
            </button>
            {user ? (
              <>
                <span className="badge badge-blue" style={{ maxWidth: 110, overflow: "hidden", textOverflow: "ellipsis" }}>
                  {user.display_name}
                </span>
                {onLogout && (
                  <button className="btn btn-sm" onClick={onLogout} title={t("退出登录", "Sign out")}>
                    <LogOut size={13} />
                  </button>
                )}
              </>
            ) : (
              onOpenAuth && (
                <button className="btn btn-sm btn-primary" onClick={onOpenAuth}>
                  <LogIn size={13} />
                  {t("登录", "Sign in")}
                </button>
              )
            )}
          </div>
        </header>

        <main className="main">
          {children}
          <footer className="site-disclaimer" role="note" aria-label={t("免责声明", "Disclaimer")}>
            <Info size={14} className="site-disclaimer-icon" aria-hidden="true" />
            <div>
              <strong>{t("免责声明：", "Disclaimer: ")}</strong>
              {t(
                "本系统所展示的行情数据、量化指标、策略回测及模拟盘功能仅用于个人学习、量化研究与技术交流，不构成任何形式的投资建议、财务建议或交易指令。加密资产价格波动剧烈，存在本金损失风险，请独立审慎决策并自行承担交易风险。",
                "All market data, quantitative indicators, strategy backtests, and paper trading tools on this site are provided solely for educational and technical research purposes and do not constitute investment, financial, or trading advice. Crypto assets carry substantial risk of loss; please evaluate independently.",
              )}
            </div>
          </footer>
        </main>

        <nav className="mobile-bottom-nav" aria-label={t("移动端主导航", "Mobile navigation")}>
          <button
            className={activeRoute === "/overview" ? "mobile-nav-btn active" : "mobile-nav-btn"}
            onClick={() => onNavigate("/overview")}
          >
            <Compass size={18} />
            <span>{t("总览", "Overview")}</span>
          </button>
          <button
            className={activeRoute === "/scanner" ? "mobile-nav-btn active" : "mobile-nav-btn"}
            onClick={() => onNavigate("/scanner")}
          >
            <BarChart3 size={18} />
            <span>{t("扫描", "Scan")}</span>
          </button>
          <button
            className={activeRoute === "/funding-carry" ? "mobile-nav-btn active" : "mobile-nav-btn"}
            onClick={() => onNavigate("/funding-carry")}
          >
            <Percent size={18} />
            <span>{t("套利", "Carry")}</span>
          </button>
          <button
            className={activeRoute === "/lab" ? "mobile-nav-btn active" : "mobile-nav-btn"}
            onClick={() => onNavigate("/lab")}
          >
            <FlaskConical size={18} />
            <span>{t("策略", "Lab")}</span>
          </button>
          <button
            className={activeRoute === "/paper" ? "mobile-nav-btn active" : "mobile-nav-btn"}
            onClick={() => onNavigate("/paper")}
          >
            <ShieldAlert size={18} />
            <span>{t("模拟盘", "Paper")}</span>
          </button>
        </nav>
      </div>
    </div>
  );
}
