import {
  ArrowRight,
  BarChart3,
  BookOpen,
  ChevronDown,
  Compass,
  GraduationCap,
  Pause,
  Play,
  ShieldAlert,
  Smartphone,
  Star,
} from "lucide-react";
import { useEffect, useState } from "react";
import { CryptoMeLogo } from "../components/CryptoMeLogo";
import { useI18n } from "../i18n";

interface GuidePageProps {
  onNavigate: (route: string) => void;
  onOpenCoinHub: (symbol: string) => void;
}

export function GuidePage({ onNavigate, onOpenCoinHub }: GuidePageProps) {
  const { t } = useI18n();
  const [activeStep, setActiveStep] = useState(0);
  const [autoPlay, setAutoPlay] = useState(true);
  const [openFaq, setOpenFaq] = useState<number | null>(0);

  const workflowSteps = [
    {
      id: 0,
      title: t("1. 看大盘定基调", "1. Set Market Bias"),
      subtitle: t("30 秒判断顺势还是防守", "30s macro regime check"),
      route: "/overview",
      routeLabel: t("进入市场总览", "Open Overview"),
      icon: Compass,
      bullets: [
        t(
          "顶部「综合方向仪」汇总 BTC 均线结构、全市场涨跌广度、稳定币净流入、资金费率与恐惧贪婪 5 大因子。",
          "The Regime Compass combines BTC trend, market breadth, stablecoin flow, funding, and Fear & Greed into one score.",
        ),
        t(
          "观察 BTC/ETH 的 Coinbase 美盘溢价（正溢价=美盘现货买盘主导）与 4h 走势。",
          "Monitor Coinbase US spot premium (positive = US institutional bid) alongside 4h structure.",
        ),
        t(
          "若发现多头费率过热或大盘空头压制，先降低仓位或切换低风险套利。",
          "When funding overheats or macro regime turns risk-off, cut leverage or pivot to 1x funding carry.",
        ),
      ],
      visualTag: "COMPASS · REGIME",
      highlight: t(
        "顺势偏多 → 找强势突破；恐慌/防守 → 轻仓或套利吃息",
        "Tailwind -> seek volume breakouts; Risk-Off -> light size or carry yield",
      ),
    },
    {
      id: 1,
      title: t("2. 筛强势与套利", "2. Screen Momentum & Carry"),
      subtitle: t("找高盈亏比机会", "Find asymmetric setups"),
      route: "/scanner",
      routeLabel: t("前往强势币动量扫描", "Open Momentum Scan"),
      icon: BarChart3,
      bullets: [
        t(
          "「强势币动量扫描」定时遍历全市场现货，按 Ross 6 条件筛选放量领涨币，并用 8 条一票否决过滤拉高出货与过热杠杆。",
          "Strong Momentum Scan scores spot gainers on Ross 6 criteria and rejects blow-off tops via 8 tri-state vetoes.",
        ),
        t(
          "「资金费率套利」监控 15 个主流永续合约的 3d/7d 年化费率，现货多+1x永续空实现 Delta 中性吃息。",
          "Funding Carry tracks 3d/7d annualized perp rates for 1x Delta-neutral yield (50% spot + 50% 1x short).",
        ),
        t(
          "所有公共数据由后台定时任务统一抓取，页面通过 SSE 自动静默更新。",
          "Background workers refresh shared market data automatically and push live SSE updates.",
        ),
      ],
      visualTag: "SCANNER · CARRY",
      highlight: t(
        "5/5 强势且无否决 = 重点观察；费率畸高 = 吃息或防插针",
        "5/5 Strong + 0 Vetoes = top focus; extreme funding = harvest carry or guard wicks",
      ),
    },
    {
      id: 2,
      title: t("3. 收藏与全科体检", "3. Watchlist & Coin Hub"),
      subtitle: t("一站式交叉验证", "Multi-module validation"),
      route: "/coin/BTCUSDT",
      routeLabel: t("看 BTC 全科体检", "Inspect BTC Hub"),
      icon: Star,
      bullets: [
        t(
          "首页「我的关注自选」支持搜索任意 Binance 合规 USDT 币种并加星标（免注册直接存浏览器，登录后云端同步）。",
          "Search and star any active USDT pair into your Watchlist (saved locally without signup, synced once signed in).",
        ),
        t(
          "点击任意币种进入「单币全模块体检页」，同屏查看 180 天 K 线与策略叠加、扫描器逐项打分、衍生品多空与相关快讯。",
          "Open any coin's Hub for 180d TA overlays, scan diagnostics, perp L/S & OI positioning, and filtered news.",
        ),
        t(
          "本地尚未缓存日线的新关注币，后台队列会自动补齐并在完成后推送刷新。",
          "Newly watched coins without local daily bars are auto-ingested in the background queue.",
        ),
      ],
      visualTag: "WATCHLIST · COIN HUB",
      highlight: t(
        "搜索加星 → 点进单币体检 → 一屏看完趋势、筹码与消息",
        "Search & star -> Open Coin Hub -> Verify trend, leverage & catalysts on one screen",
      ),
    },
    {
      id: 3,
      title: t("4. 组合风控与演练", "4. Risk Check & Paper Practice"),
      subtitle: t("控制回撤、验证纪律", "Cap drawdowns & test discipline"),
      route: "/insights",
      routeLabel: t("前往复盘与工具", "Open Review & Tools"),
      icon: ShieldAlert,
      bullets: [
        t(
          "「复盘与工具 → 组合相关性体检」一键算出你关注的几个币是否高度同涨同跌（避免伪分散同时腰斩）。",
          "Portfolio Checkup computes pairwise return correlations across your coins to catch hidden concentration risk.",
        ),
        t(
          "「模拟盘 & 风控执行台」提供 $10,000 模拟账本（含双边手续费与滑点）和硬止损/STOP 熔断练习。",
          "Paper Trading gives you an isolated $10,000 ledger with realistic fees/slippage and STOP circuit breakers.",
        ),
        t(
          "「信号胜率追踪」公开展示历史无否决候选在 +1d/+3d/+7d 的真实表现。",
          "Public Track Record logs genuine +1d/+3d/+7d forward returns of unvetoed scan alerts.",
        ),
      ],
      visualTag: "RISK · PAPER",
      highlight: t(
        "平均相关性 > 0.78 需警惕集中风险；先模拟验证再交易",
        "Avg correlation > 0.78 signals concentrated beta; validate discipline in paper mode first",
      ),
    },
  ];

  const faqs = [
    {
      q: t("数据需要我手动点击刷新吗？", "Do I need to manually refresh market data?"),
      a: t(
        "不需要。系统后台调度器会定时更新全市场行情、衍生品、资讯、动量扫描与资金费率，并通过 SSE 实时通道自动推送给前端无感刷新。",
        "No. Background scheduler jobs refresh quotes, derivatives, news feeds, momentum scans (15m), and carry rates automatically, pushing silent SSE updates to the browser.",
      ),
    },
    {
      q: t("必须注册账号才能使用吗？", "Is sign-up required?"),
      a: t(
        "不强制。未登录游客可以直接看市场总览、单币体检、信号胜率、组合相关性体检，并在本机浏览器保存自选列表。仅当需要跨设备同步自选、启用独立模拟盘账本或保存每日推送订阅时，才建议登录（支持国内手机可用的邮箱 6 位验证码及 Google/GitHub）。",
        "No. Guests have full read access to Overview, Coin Hub, Track Record, Portfolio Checkup, and local browser Watchlist. Sign in via Email OTP, Google, or GitHub only when you want cross-device sync, an isolated Paper ledger, or alert subscriptions.",
      ),
    },
    {
      q: t("手机上怎么像 App 一样打开？", "How do I install CryptoMe on mobile like an app?"),
      a: t(
        "网站已针对手机小屏做底部 5 Tab 导航与 PWA 桌面化适配：在 iPhone Safari 点击「分享 → 添加到主屏幕」，或在 Android Chrome 点击「安装应用」，即可获得全屏独立图标体验。",
        "CryptoMe ships as a responsive PWA with 5 bottom navigation tabs: in iOS Safari tap Share -> Add to Home Screen, or in Android Chrome tap Install App.",
      ),
    },
    {
      q: t("这里的数据和策略能直接自动实盘下单吗？", "Can CryptoMe execute live orders automatically?"),
      a: t(
        "不能。本平台实盘通道默认锁定，所有评分、指标和模拟盘均用于个人量化研究与交易纪律辅助，不构成任何投资建议。",
        "No. Live execution channels remain locked by default. All analytics, signals, and paper trading tools are strictly for educational research and risk-discipline training.",
      ),
    },
  ];

  useEffect(() => {
    if (!autoPlay) return;
    const timer = window.setInterval(() => {
      setActiveStep((prev) => (prev + 1) % workflowSteps.length);
    }, 4200);
    return () => window.clearInterval(timer);
  }, [autoPlay, workflowSteps.length]);

  const current = workflowSteps[activeStep];
  const StepIcon = current.icon;

  return (
    <div>
      {/* Unified Help Center Top Switcher */}
      <div className="help-topbar">
        <div className="help-switcher" role="tablist" aria-label={t("帮助中心子模块", "Help Center Tabs")}>
          <button
            type="button"
            className="help-switch-btn active"
            onClick={() => onNavigate("/guide")}
          >
            <BookOpen size={14} />
            {t("操作指南", "User Guide")}
          </button>
          <button
            type="button"
            className="help-switch-btn"
            onClick={() => onNavigate("/tech-guide")}
          >
            <GraduationCap size={14} />
            {t("技术指南", "Tech Glossary")}
          </button>
        </div>
        <span className="text-muted mono" style={{ fontSize: 11.5 }}>
          {t("帮助中心 · 上手流程与功能速查", "Help Center · Workflow & Quick Reference")}
        </span>
      </div>

      {/* Hero */}
      <section className="card guide-hero" style={{ marginBottom: 16 }}>
        <div className="guide-hero-inner">
          <div>
            <CryptoMeLogo
              size={42}
              showWordmark
              onClick={() => onNavigate("/overview")}
              title={t("返回主页", "Back to Overview")}
            />
            <h1 className="page-title" style={{ marginTop: 14 }}>
              {t("60 秒上手 CryptoMe Quant (Crypto → Me) 量化工作台", "60-Second Guide to CryptoMe Quant (Crypto → Me)")}
            </h1>
            <p className="page-desc" style={{ maxWidth: 640 }}>
              {t(
                "从宏观情绪与美盘资金流向出发，经过全市场动量筛选与一票否决过滤，最终落到单币多维体检与组合风控演练。",
                "Start with macro regime & US spot flows, filter momentum gainers with hard risk vetoes, and validate every trade in Coin Hub & Paper Guardrails.",
              )}
            </p>
            <div className="actions-row" style={{ marginTop: 14 }}>
              <span className="badge badge-ok">
                <span className="guide-pulse-dot" />
                {t("后台定时采集 · 自动推送", "Auto-Synced Background Pipeline")}
              </span>
              <span className="badge badge-blue">{t("免注册直接使用", "No Sign-Up Required")}</span>
              <span className="badge badge-neutral">{t("支持手机端 PWA", "Mobile PWA Ready")}</span>
            </div>
          </div>

          <div className="actions-row">
            <button
              className="btn"
              onClick={() => onNavigate("/tech-guide")}
            >
              <GraduationCap size={14} />
              {t("技术指标与公式百科", "Technical Glossary")}
            </button>
            <button
              className="btn btn-primary"
              onClick={() => onNavigate("/overview")}
            >
              {t("立即开始看盘", "Launch Overview")}
              <ArrowRight size={14} />
            </button>
          </div>
        </div>
      </section>

      {/* Interactive 4-Step Animated Workflow */}
      <section className="card" style={{ marginBottom: 16 }}>
        <div className="section-title">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <BookOpen size={15} />
            {t("四步交互式使用流程（点击步骤查看详情）", "4-Step Interactive Workflow (Click any step)")}
          </span>
          <button
            className="btn btn-sm"
            onClick={() => setAutoPlay((v) => !v)}
          >
            {autoPlay ? <Pause size={12} /> : <Play size={12} />}
            {autoPlay ? t("自动演示中", "Auto-Playing") : t("已暂停演示", "Paused")}
          </button>
        </div>

        {/* Animated SVG Connector Bar */}
        <div className="guide-flow-rail" aria-hidden="true">
          <svg viewBox="0 0 800 18" preserveAspectRatio="none" className="guide-flow-svg">
            <line x1="40" y1="9" x2="760" y2="9" stroke="#e5e5e5" strokeWidth="2" />
            <line
              x1="40"
              y1="9"
              x2="760"
              y2="9"
              stroke="#137a4b"
              strokeWidth="2.5"
              strokeDasharray="10 8"
              className="guide-flow-line"
            />
          </svg>
        </div>

        <div className="guide-steps-grid">
          {workflowSteps.map((st, idx) => {
            const Icon = st.icon;
            const active = idx === activeStep;
            return (
              <button
                key={st.id}
                type="button"
                className={active ? "guide-step-card active" : "guide-step-card"}
                onClick={() => {
                  setActiveStep(idx);
                  setAutoPlay(false);
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <span className="guide-step-icon">
                    <Icon size={15} />
                  </span>
                  <span className="mono" style={{ fontSize: 10.5, color: "var(--mute)" }}>
                    STEP 0{idx + 1}
                  </span>
                </div>
                <div style={{ fontWeight: 600, fontSize: 13.5, marginTop: 8 }}>{st.title}</div>
                <div style={{ fontSize: 12, color: "var(--body)", marginTop: 2 }}>
                  {st.subtitle}
                </div>
              </button>
            );
          })}
        </div>

        {/* Active Step Spotlight */}
        <div key={current.id} className="guide-spotlight">
          <div className="guide-spotlight-head">
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span className="badge badge-ok">
                <StepIcon size={12} />
                {current.visualTag}
              </span>
              <strong style={{ fontSize: 15 }}>{current.title}</strong>
              <span className="text-muted" style={{ fontSize: 13 }}>
                — {current.highlight}
              </span>
            </div>
            <button
              className="btn btn-sm btn-primary"
              onClick={() =>
                current.route.startsWith("/coin/")
                  ? onOpenCoinHub("BTCUSDT")
                  : onNavigate(current.route)
              }
            >
              {current.routeLabel}
              <ArrowRight size={13} />
            </button>
          </div>
          <ul className="guide-bullet-list">
            {current.bullets.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        </div>
      </section>

      {/* Visual Cheat Sheet */}
      <section className="coin-hub-grid" style={{ marginBottom: 16 }}>
        {/* 1. OI 4 Quadrants */}
        <div className="card">
          <div className="section-title">{t("图解 1 · 持仓量 (OI) 与价格四象限", "Diagram 1 · Price vs Open Interest Quadrants")}</div>
          <div className="quad-grid">
            <div className="quad-cell quad-pos">
              <div className="quad-title">{t("价涨 + OI 增 · 多头建仓", "Price↑ + OI↑ · Long Build")}</div>
              <div className="quad-desc">{t("增量杠杆主动做多，趋势推动力强，顺势信号。", "Fresh longs actively entering; strong trend confirmation.")}</div>
            </div>
            <div className="quad-cell quad-warn">
              <div className="quad-title">{t("价涨 + OI 减 · 空头回补", "Price↑ + OI↓ · Short Cover")}</div>
              <div className="quad-desc">{t("空头平仓推高价格，延续性需现货买盘接力。", "Driven by shorts covering; needs spot follow-through.")}</div>
            </div>
            <div className="quad-cell quad-neg">
              <div className="quad-title">{t("价跌 + OI 增 · 空头加码", "Price↓ + OI↑ · Short Build")}</div>
              <div className="quad-desc">{t("下跌伴随新空单进场，下破惯性较强，谨慎抄底。", "Fresh shorts pressing lower; avoid catching knives.")}</div>
            </div>
            <div className="quad-cell quad-neutral">
              <div className="quad-title">{t("价跌 + OI 减 · 多头出清", "Price↓ + OI↓ · Long Unwind")}</div>
              <div className="quad-desc">{t("杠杆踩踏或止损释放抛压，常接近阶段性企稳区。", "Deleveraging sell-off clearing leveraged longs.")}</div>
            </div>
          </div>
        </div>

        {/* 2. Smart Money vs Retail */}
        <div className="card">
          <div className="section-title">{t("图解 2 · 大户持仓 vs 散户人数背离", "Diagram 2 · Whale vs Retail L/S Divergence")}</div>
          <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--body)" }}>
            {t(
              "只看全网人数多空比容易被散户情绪误导；把「大户按仓位多空比」与「全网按人数多空比」对照看更有分辨力：",
              "Global account headcount L/S skews retail; comparing Top-Trader Position L/S against Global Account L/S reveals smart-money divergence:",
            )}
          </p>
          <div className="guide-demo-box">
            <div className="deriv-box-head">
              <span>{t("大户持仓多空比（聪明钱仓位）", "Top Trader L/S (Smart Money)")}</span>
              <strong className="mono text-pos">1.85 ({t("偏多", "Long")})</strong>
            </div>
            <div className="ratio-bar">
              <div className="ratio-long guide-bar-anim" style={{ width: "65%" }} />
              <div className="ratio-short" style={{ width: "35%" }} />
            </div>
            <div className="deriv-box-head" style={{ marginTop: 10 }}>
              <span>{t("全网账户多空比（散户人数）", "Global Accounts L/S (Retail)")}</span>
              <strong className="mono text-neg">0.92 ({t("偏空", "Short")})</strong>
            </div>
            <div className="ratio-bar">
              <div className="ratio-long" style={{ width: "48%" }} />
              <div className="ratio-short" style={{ width: "52%" }} />
            </div>
            <div style={{ marginTop: 10, fontSize: 12, color: "var(--body)" }}>
              {t(
                "解读：大户真金白银偏多而散户犹豫/偏空时，往往具备更好的顺势上涨弹性；反之若散户极度追多而大户撤退，警惕插针。",
                "Takeaway: Whales leaning long while retail hesitates supports upside continuation; retail FOMO without whale backing warns of liquidation wicks.",
              )}
            </div>
          </div>
        </div>

        {/* 3. Fear & Greed + Coinbase Premium */}
        <div className="card">
          <div className="section-title">{t("图解 3 · 恐惧贪婪标尺 & 美盘溢价", "Diagram 3 · Fear & Greed & US Spot Premium")}</div>
          <div className="guide-fng-scale">
            <div className="guide-fng-bar" />
            <div className="guide-fng-labels mono">
              <span>{t("0 极度恐惧（关注左侧企稳）", "0 Extreme Fear")}</span>
              <span>{t("50 中性", "50 Neutral")}</span>
              <span>{t("100 极度贪婪（提高止盈）", "100 Extreme Greed")}</span>
            </div>
          </div>
          <div className="check-list" style={{ marginTop: 12 }}>
            <div className="check-item">
              <span>Coinbase {t("溢价", "Premium")} &gt; +5 bps</span>
              <span className="badge badge-ok">{t("美盘现货买盘主导", "US Spot Buying")}</span>
            </div>
            <div className="check-item">
              <span>Coinbase {t("溢价", "Premium")} &lt; -5 bps</span>
              <span className="badge badge-neg badge-danger">{t("美盘现货存在抛压", "US Spot Selling")}</span>
            </div>
            <div className="check-item">
              <span>{t("稳定币 7d 净增发为正", "Positive 7d Stablecoin Flow")}</span>
              <span className="badge badge-blue">{t("场外增量资金入场", "Fresh Dry Powder")}</span>
            </div>
          </div>
        </div>

        {/* 4. Mobile & Non-Mandatory Auth */}
        <div className="card">
          <div className="section-title">
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <Smartphone size={15} />
              {t("图解 4 · 手机端 & 免注册使用方式", "Diagram 4 · Mobile PWA & No-Signup Mode")}
            </span>
          </div>
          <div className="check-list">
            <div className="check-item">
              <span>{t("Step 1 · 零门槛使用", "Step 1 · Instant Access")}</span>
              <span className="text-muted">{t("打开即看，自选币直接保存在当前浏览器", "Open and use; guest watchlist persists locally")}</span>
            </div>
            <div className="check-item">
              <span>{t("Step 2 · 手机桌面化 (PWA)", "Step 2 · Install as Mobile App")}</span>
              <span className="text-muted">{t("Safari 分享 → 添加到主屏幕 / Chrome 安装应用", "iOS Safari Share -> Add to Home Screen / Android Install")}</span>
            </div>
            <div className="check-item">
              <span>{t("Step 3 · 按需登录同步", "Step 3 · Optional Sync")}</span>
              <span className="text-muted">{t("用邮箱验证码/Google/GitHub 解锁多端同步与推送", "Sign in via Email OTP, Google, or GitHub for cloud sync & alerts")}</span>
            </div>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section className="card">
        <div className="section-title">{t("常见问题 (FAQ)", "Frequently Asked Questions")}</div>
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {faqs.map((item, idx) => {
            const isOpen = openFaq === idx;
            return (
              <div key={item.q} className="faq-item">
                <button
                  type="button"
                  className="faq-trigger"
                  onClick={() => setOpenFaq(isOpen ? null : idx)}
                >
                  <span>{item.q}</span>
                  <ChevronDown
                    size={15}
                    style={{
                      transform: isOpen ? "rotate(180deg)" : "rotate(0deg)",
                      transition: "transform 160ms ease",
                    }}
                  />
                </button>
                {isOpen && <div className="faq-body">{item.a}</div>}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
