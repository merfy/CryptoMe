import { useState } from "react";
import type { TermId } from "../data/techGlossary";
import { useI18n } from "../i18n";

function FundingCarryCalc({ isDeltaNeutral = false }: { isDeltaNeutral?: boolean }) {
  const { t } = useI18n();
  const [rateBps, setRateBps] = useState(3); // 0.03% = 3 bps per 8h
  const ratePct = rateBps / 100;
  const apyPct = ratePct * 3 * 365;
  const capital = 10000;
  const notional = isDeltaNeutral ? capital * 0.5 : capital;
  const dailyUsd = notional * (ratePct / 100) * 3;
  const yearlyUsd = dailyUsd * 365;
  const isPos = rateBps >= 0;

  return (
    <div className="tech-visual-box">
      <div className="tech-calc-head">
        <span style={{ fontWeight: 600, fontSize: 12 }}>
          {isDeltaNeutral
            ? t("交互演示：1x Delta 中性 ($10,000 本金)", "Interactive: 1x Delta-Neutral ($10,000 Capital)")
            : t("交互试算：8h 资金费率年化转换", "Interactive: 8h Funding -> Annualized APY")}
        </span>
        <span className={`badge ${isPos ? "badge-ok" : "badge-warn"} mono`}>
          8h: {ratePct > 0 ? `+${ratePct.toFixed(2)}%` : `${ratePct.toFixed(2)}%`} →{" "}
          {t("年化", "APR")} {apyPct > 0 ? `+${apyPct.toFixed(1)}%` : `${apyPct.toFixed(1)}%`}
        </span>
      </div>

      <div className="tech-calc-slider-row">
        <label className="mono text-muted" style={{ fontSize: 11.5 }}>
          {t("调整 8h 费率:", "8h Rate:")}
        </label>
        <input
          type="range"
          min={-2}
          max={10}
          step={0.5}
          value={rateBps}
          onChange={(e) => setRateBps(Number(e.target.value))}
          style={{ flex: 1, accentColor: "#137a4b" }}
        />
      </div>

      <svg viewBox="0 0 360 70" className="tech-svg" role="img" aria-label={t("资金费率流向动画", "Funding flow diagram")}>
        <rect x="6" y="14" width="100" height="42" rx="6" fill="#ffffff" stroke="#d4d4d4" />
        <text x="56" y="32" textAnchor="middle" fontSize="11" fontWeight="600" fill="#171717">
          {isDeltaNeutral ? t("现货多 50%", "50% Spot Long") : t("永续多头", "Perp Longs")}
        </text>
        <text x="56" y="47" textAnchor="middle" fontSize="10" fill="#737373" fontFamily="monospace">
          {isDeltaNeutral ? "$5,000 Spot" : "Long Lever"}
        </text>

        <rect x="254" y="14" width="100" height="42" rx="6" fill="#ffffff" stroke="#d4d4d4" />
        <text x="304" y="32" textAnchor="middle" fontSize="11" fontWeight="600" fill="#171717">
          {isDeltaNeutral ? t("1x 永续空 50%", "50% 1x Short") : t("永续空头", "Perp Shorts")}
        </text>
        <text x="304" y="47" textAnchor="middle" fontSize="10" fill="#737373" fontFamily="monospace">
          {isDeltaNeutral ? "$5,000 Short" : "Short Hedger"}
        </text>

        <line
          x1={isPos ? 114 : 246}
          y1="35"
          x2={isPos ? 246 : 114}
          y2="35"
          stroke={isPos ? "#137a4b" : "#c50000"}
          strokeWidth="2.5"
          strokeDasharray="6 5"
          className="tech-flow-line"
        />
        <text
          x="180"
          y="25"
          textAnchor="middle"
          fontSize="10.5"
          fontWeight="600"
          fill={isPos ? "#137a4b" : "#c50000"}
          fontFamily="monospace"
        >
          {isPos ? t("多头付息给空头 →", "Longs Pay Shorts →") : t("← 空头付息给多头", "← Shorts Pay Longs")}
        </text>
        <text x="180" y="53" textAnchor="middle" fontSize="10" fill="#525252" fontFamily="monospace">
          {isDeltaNeutral
            ? t(
                `日收息 $${dailyUsd.toFixed(2)} · 组合年化 ${(apyPct * 0.5).toFixed(1)}% ($${yearlyUsd.toFixed(0)}/yr)`,
                `$${dailyUsd.toFixed(2)}/day · Net APR ${(apyPct * 0.5).toFixed(1)}% ($${yearlyUsd.toFixed(0)}/yr)`,
              )
            : t(`1x 名义 $10k 日收 $${dailyUsd.toFixed(2)}`, `$10k 1x Notional: $${dailyUsd.toFixed(2)}/day`)}
        </text>
      </svg>
    </div>
  );
}

function VolTargetCalc() {
  const { t } = useI18n();
  const [vol, setVol] = useState(65);
  const target = 25;
  const btcVol = 40;
  const wCoin = Math.min(100, (target / vol) * 100);
  const wBtc = Math.min(100, (target / btcVol) * 100);

  return (
    <div className="tech-visual-box">
      <div className="tech-calc-head">
        <span style={{ fontWeight: 600, fontSize: 12 }}>
          {t("交互试算：波动率目标自动控仓 (σ_target = 25%)", "Interactive: Volatility-Targeted Sizing (σ_target = 25%)")}
        </span>
        <span className="badge badge-blue mono">
          {t(`山寨波动 ${vol}% → 权重 ${wCoin.toFixed(1)}%`, `Alt σ=${vol}% -> Wt ${wCoin.toFixed(1)}%`)}
        </span>
      </div>
      <div className="tech-calc-slider-row">
        <label className="mono text-muted" style={{ fontSize: 11.5 }}>
          {t("模拟 20日年化波动 σ_20d:", "Simulated 20d Vol σ_20d:")}
        </label>
        <input
          type="range"
          min={15}
          max={120}
          step={5}
          value={vol}
          onChange={(e) => setVol(Number(e.target.value))}
          style={{ flex: 1, accentColor: "#0b6bcb" }}
        />
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 8 }}>
        <div>
          <div className="deriv-box-foot mono" style={{ marginBottom: 4 }}>
            <span>{t("BTC 基准 (σ=40%)", "BTC Benchmark (σ=40%)")}</span>
            <strong>{wBtc.toFixed(1)}% {t("仓位系数", "scale")}</strong>
          </div>
          <div className="ratio-bar">
            <div style={{ width: `${wBtc}%`, background: "#137a4b", transition: "width 200ms ease" }} />
          </div>
        </div>
        <div>
          <div className="deriv-box-foot mono" style={{ marginBottom: 4 }}>
            <span>{t(`高波动山寨 (σ=${vol}%)`, `Volatile Alt (σ=${vol}%)`)}</span>
            <strong>{wCoin.toFixed(1)}% {t("仓位系数", "scale")}</strong>
          </div>
          <div className="ratio-bar">
            <div style={{ width: `${wCoin}%`, background: "#0b6bcb", transition: "width 200ms ease" }} />
          </div>
        </div>
      </div>
    </div>
  );
}

function RiskCorrCalc() {
  const { t } = useI18n();
  const [riskPct, setRiskPct] = useState(1.0);
  const [stopDistPct, setStopDistPct] = useState(4.0);
  const equity = 10000;
  const oneR = (equity * riskPct) / 100;
  const posSize = oneR / (stopDistPct / 100);

  return (
    <div className="tech-visual-box">
      <div className="tech-calc-head">
        <span style={{ fontWeight: 600, fontSize: 12 }}>
          {t("交互试算：1R 以损定仓 ($10,000 账户)", "Interactive: 1R Stop-Based Sizing ($10,000 Acct)")}
        </span>
        <span className="badge badge-ok mono">
          1R = ${oneR.toFixed(0)} · {t("建议仓位", "Size")} ${posSize.toFixed(0)}
        </span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginTop: 6 }}>
        <div>
          <div className="mono text-muted" style={{ fontSize: 11 }}>
            {t("单笔允许亏 (Risk%):", "Risk % per trade:")} <strong>{riskPct.toFixed(1)}%</strong>
          </div>
          <input
            type="range"
            min={0.5}
            max={3.0}
            step={0.5}
            value={riskPct}
            onChange={(e) => setRiskPct(Number(e.target.value))}
            style={{ width: "100%", accentColor: "#137a4b" }}
          />
        </div>
        <div>
          <div className="mono text-muted" style={{ fontSize: 11 }}>
            {t("止损距离 |Entry-Stop|:", "Stop Width |Entry-Stop|:")} <strong>{stopDistPct.toFixed(1)}%</strong>
          </div>
          <input
            type="range"
            min={1}
            max={15}
            step={0.5}
            value={stopDistPct}
            onChange={(e) => setStopDistPct(Number(e.target.value))}
            style={{ width: "100%", accentColor: "#c50000" }}
          />
        </div>
      </div>
      <div className="tech-mini-matrix mono">
        <div className="tech-matrix-cell cell-self">BTC-BTC 1.00</div>
        <div className="tech-matrix-cell cell-danger">ETH-SOL 0.89 {t("高危集中", "Crowded")}</div>
        <div className="tech-matrix-cell cell-ok">BTC-PAXG 0.14 {t("分散", "Diversified")}</div>
      </div>
    </div>
  );
}

export function TechTermVisual({ termId }: { termId: TermId }) {
  const { t } = useI18n();

  switch (termId) {
    case "funding_rate":
      return <FundingCarryCalc isDeltaNeutral={false} />;
    case "delta_neutral_carry":
      return <FundingCarryCalc isDeltaNeutral />;
    case "tsmom_vol_target":
      return <VolTargetCalc />;
    case "r_multiple_corr":
      return <RiskCorrCalc />;

    case "regime_compass":
      return (
        <div className="tech-visual-box">
          <svg viewBox="0 0 360 78" className="tech-svg" role="img" aria-label={t("综合方向仪刻度演示", "Market regime gauge")}>
            <defs>
              <linearGradient id="compassGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stopColor="#c50000" />
                <stop offset="50%" stopColor="#a3a3a3" />
                <stop offset="100%" stopColor="#137a4b" />
              </linearGradient>
            </defs>
            <text x="16" y="18" fontSize="10.5" fill="#737373" fontFamily="monospace">
              {t("趋势 + 广度 + 稳定币 + 费率 + 情绪 → [-10, +10]", "Trend + Breadth + Stablecoins + Funding + F&G -> [-10, +10]")}
            </text>
            <rect x="16" y="28" width="328" height="12" rx="6" fill="url(#compassGrad)" opacity="0.88" />
            <line x1="180" y1="24" x2="180" y2="44" stroke="#171717" strokeWidth="1.5" />
            <circle cx="272" cy="34" r="7" fill="#171717" stroke="#ffffff" strokeWidth="2" className="guide-pulse-dot-svg" />
            <text x="16" y="60" fontSize="10" fill="#c50000" fontFamily="monospace">{t("-10 防守", "-10 Risk-Off")}</text>
            <text x="164" y="60" fontSize="10" fill="#525252" fontFamily="monospace">{t("0 震荡", "0 Mixed")}</text>
            <text x="248" y="60" fontSize="10" fontWeight="700" fill="#137a4b" fontFamily="monospace">{t("+6 顺势偏多", "+6 Tailwind")}</text>
          </svg>
        </div>
      );

    case "coinbase_premium":
      return (
        <div className="tech-visual-box">
          <svg viewBox="0 0 360 72" className="tech-svg" role="img" aria-label={t("Coinbase 溢价对比", "Coinbase premium spread")}>
            <text x="14" y="22" fontSize="11" fill="#525252">{t("Coinbase 美盘现货", "Coinbase USD Spot")}</text>
            <rect x="135" y="11" width="170" height="14" rx="4" fill="#137a4b" className="guide-bar-anim" />
            <text x="312" y="22" fontSize="10.5" fontWeight="600" fill="#137a4b" fontFamily="monospace">$95,140</text>
            <text x="14" y="48" fontSize="11" fill="#525252">{t("Binance 离岸现货", "Binance USDT Spot")}</text>
            <rect x="135" y="37" width="145" height="14" rx="4" fill="#737373" />
            <text x="287" y="48" fontSize="10.5" fill="#525252" fontFamily="monospace">$95,000</text>
            <text x="135" y="66" fontSize="10.5" fontWeight="600" fill="#137a4b" fontFamily="monospace">
              {t("价差 +$140 → +14.7 bps (美盘主动抢筹)", "Spread +$140 -> +14.7 bps (US spot bid)")}
            </text>
          </svg>
        </div>
      );

    case "fear_greed":
      return (
        <div className="tech-visual-box">
          <div className="guide-fng-scale">
            <div className="guide-fng-bar" />
            <div className="guide-fng-labels mono">
              <span>{t("0 极度恐惧", "0 Extreme Fear")}</span>
              <span>25</span>
              <span>{t("50 中性", "50 Neutral")}</span>
              <span>75</span>
              <span>{t("100 极度贪婪", "100 Extreme Greed")}</span>
            </div>
          </div>
        </div>
      );

    case "stablecoin_flow":
      return (
        <div className="tech-visual-box">
          <svg viewBox="0 0 360 72" className="tech-svg" role="img" aria-label={t("稳定币净流入水位", "Stablecoin inflow chart")}>
            <rect x="16" y="34" width="60" height="28" rx="4" fill="#d4d4d4" />
            <rect x="92" y="28" width="60" height="34" rx="4" fill="#a3a3a3" />
            <rect x="168" y="20" width="60" height="42" rx="4" fill="#137a4b" opacity="0.7" />
            <rect x="244" y="10" width="60" height="52" rx="4" fill="#137a4b" className="guide-bar-anim" />
            <text x="312" y="24" fontSize="10.5" fontWeight="700" fill="#137a4b" fontFamily="monospace">+1.8%</text>
            <text x="312" y="39" fontSize="10" fill="#525252" fontFamily="monospace">{t("增量活水", "Net Inflow")}</text>
          </svg>
        </div>
      );

    case "dominance_altseason":
      return (
        <div className="tech-visual-box">
          <div className="deriv-box-foot mono" style={{ marginBottom: 6 }}>
            <span>{t("≤ 25 BTC 吸血", "<= 25 BTC Season")}</span>
            <span>{t("50 中性", "50 Neutral")}</span>
            <span className="text-pos">{t("≥ 75 山寨季", ">= 75 Altseason")}</span>
          </div>
          <div className="ratio-bar" style={{ height: 12 }}>
            <div style={{ width: "32%", background: "#ab570a" }} />
            <div style={{ width: "43%", background: "#a3a3a3" }} />
            <div style={{ width: "25%", background: "#137a4b" }} />
          </div>
        </div>
      );

    case "market_breadth":
      return (
        <div className="tech-visual-box">
          <div className="deriv-box-foot mono" style={{ marginBottom: 6 }}>
            <span className="text-pos">{t("24h 上涨家数 64%", "24h Advancing 64%")}</span>
            <span className="text-neg">{t("下跌 36%", "Declining 36%")}</span>
          </div>
          <div className="ratio-bar" style={{ height: 12 }}>
            <div className="ratio-long guide-bar-anim" style={{ width: "64%" }} />
            <div className="ratio-short" style={{ width: "36%" }} />
          </div>
        </div>
      );

    case "basis_bps":
      return (
        <div className="tech-visual-box">
          <svg viewBox="0 0 360 66" className="tech-svg" role="img" aria-label={t("期现基差示意", "Perp-Spot basis convergence")}>
            <line x1="20" y1="44" x2="340" y2="44" stroke="#737373" strokeWidth="1.5" strokeDasharray="4 4" />
            <text x="20" y="58" fontSize="10" fill="#525252" fontFamily="monospace">{t("Spot $200.00 (现货基准)", "Spot $200.00 (Index Anchor)")}</text>
            <path d="M 20 44 Q 140 12 220 18 T 330 42" fill="none" stroke="#0b6bcb" strokeWidth="2.5" className="tech-draw-line" />
            <text x="155" y="14" fontSize="10.5" fontWeight="600" fill="#0b6bcb" fontFamily="monospace">{t("+20 bps 升水收敛", "+20 bps Contango Convergence")}</text>
          </svg>
        </div>
      );

    case "open_interest":
      return (
        <div className="tech-visual-box">
          <div className="quad-grid">
            <div className="quad-cell quad-pos">
              <div className="quad-title">{t("价涨 + OI 增", "Price↑ + OI↑")}</div>
              <div className="quad-desc">{t("新多主动进场（最强）", "Long Build (Strongest)")}</div>
            </div>
            <div className="quad-cell quad-warn">
              <div className="quad-title">{t("价涨 + OI 降", "Price↑ + OI↓")}</div>
              <div className="quad-desc">{t("空头回补止损", "Short Cover Rally")}</div>
            </div>
            <div className="quad-cell quad-neg">
              <div className="quad-title">{t("价跌 + OI 增", "Price↓ + OI↑")}</div>
              <div className="quad-desc">{t("新空主动打压", "Short Build Pressure")}</div>
            </div>
            <div className="quad-cell quad-neutral">
              <div className="quad-title">{t("价跌 + OI 降", "Price↓ + OI↓")}</div>
              <div className="quad-desc">{t("多头爆仓去杠杆", "Long Unwind / Flush")}</div>
            </div>
          </div>
        </div>
      );

    case "long_short_ratio":
      return (
        <div className="tech-visual-box">
          <div className="deriv-box-foot mono" style={{ marginBottom: 4 }}>
            <span>{t("大户持仓多空", "Top Trader L/S")}</span>
            <span className="text-pos">64% {t("多", "L")} / 36% {t("空", "S")} (1.78)</span>
          </div>
          <div className="ratio-bar" style={{ marginBottom: 8 }}>
            <div className="ratio-long guide-bar-anim" style={{ width: "64%" }} />
            <div className="ratio-short" style={{ width: "36%" }} />
          </div>
          <div className="deriv-box-foot mono" style={{ marginBottom: 4 }}>
            <span>{t("全网散户人数多空", "Global Retail Accounts L/S")}</span>
            <span className="text-neg">42% {t("多", "L")} / 58% {t("空", "S")} (0.72)</span>
          </div>
          <div className="ratio-bar">
            <div className="ratio-long" style={{ width: "42%" }} />
            <div className="ratio-short" style={{ width: "58%" }} />
          </div>
        </div>
      );

    case "taker_ratio":
      return (
        <div className="tech-visual-box">
          <div className="deriv-box-foot mono" style={{ marginBottom: 6 }}>
            <span className="text-pos">{t("主动买入 Taker Buy 56%", "Taker Buy 56%")}</span>
            <span className="text-neg">{t("主动卖出 44%", "Taker Sell 44%")}</span>
          </div>
          <div className="ratio-bar" style={{ height: 12 }}>
            <div className="ratio-long guide-bar-anim" style={{ width: "56%" }} />
            <div className="ratio-short" style={{ width: "44%" }} />
          </div>
        </div>
      );

    case "rvol50":
      return (
        <div className="tech-visual-box">
          <svg viewBox="0 0 360 68" className="tech-svg" role="img" aria-label={t("RVOL50 放量突破对比", "RVOL50 breakout bar comparison")}>
            <rect x="24" y="42" width="38" height="20" rx="3" fill="#d4d4d4" />
            <rect x="74" y="38" width="38" height="24" rx="3" fill="#d4d4d4" />
            <rect x="124" y="40" width="38" height="22" rx="3" fill="#d4d4d4" />
            <rect x="174" y="41" width="38" height="21" rx="3" fill="#d4d4d4" />
            <line x1="16" y1="40" x2="344" y2="40" stroke="#737373" strokeWidth="1" strokeDasharray="4 3" />
            <rect x="234" y="10" width="44" height="52" rx="3" fill="#137a4b" className="guide-bar-anim" />
            <text x="288" y="24" fontSize="11" fontWeight="700" fill="#137a4b" fontFamily="monospace">2.58x</text>
            <text x="288" y="36" fontSize="10" fill="#525252" fontFamily="monospace">{t("50日均量线", "50d Avg Vol")}</text>
          </svg>
        </div>
      );

    case "ross_veto":
      return (
        <div className="tech-visual-box">
          <div className="tech-pipeline-row mono">
            <span className="badge badge-blue">{t("全市场现货", "All Spot Pairs")}</span>
            <span>→</span>
            <span className="badge badge-neutral">{t("Ross 5 条打分 (≥4/5)", "Ross 5-Score (≥4/5)")}</span>
            <span>→</span>
            <span className="badge badge-danger">{t("8 条一票否决滤网", "8 Veto Gates")}</span>
            <span>→</span>
            <span className="badge badge-ok">{t("0 否决高胜率池", "0-Veto Leaders")}</span>
          </div>
        </div>
      );

    case "donchian_atr":
      return (
        <div className="tech-visual-box">
          <svg viewBox="0 0 360 76" className="tech-svg" role="img" aria-label={t("唐奇安通道与ATR追踪止损", "Donchian breakout & ATR trailing stop")}>
            <line x1="16" y1="22" x2="344" y2="22" stroke="#0b6bcb" strokeWidth="1.5" strokeDasharray="5 4" />
            <text x="18" y="15" fontSize="10" fill="#0b6bcb" fontFamily="monospace">{t("HH_20 唐奇安上轨突破入场", "HH_20 Donchian Breakout Entry")}</text>
            <polyline
              points="20,48 70,38 120,42 170,26 210,18 260,12 315,16"
              fill="none"
              stroke="#171717"
              strokeWidth="2.2"
              className="tech-draw-line"
            />
            <polyline
              points="170,56 210,46 260,36 315,36"
              fill="none"
              stroke="#c50000"
              strokeWidth="2"
              strokeDasharray="4 3"
            />
            <text x="192" y="66" fontSize="10" fill="#c50000" fontFamily="monospace">{t("Stop = HH - 2×ATR (只上移)", "Stop = HH - 2×ATR (Ratchets Up)")}</text>
          </svg>
        </div>
      );

    case "sma_ema":
      return (
        <div className="tech-visual-box">
          <svg viewBox="0 0 360 72" className="tech-svg" role="img" aria-label={t("均线结构与偏离度", "SMA/EMA bias diagram")}>
            <path d="M 16 56 Q 160 48 340 24" fill="none" stroke="#737373" strokeWidth="2" strokeDasharray="5 4" />
            <path d="M 16 54 Q 140 36 220 28 T 340 14" fill="none" stroke="#137a4b" strokeWidth="2.4" className="tech-draw-line" />
            <text x="20" y="20" fontSize="10.5" fill="#137a4b" fontFamily="monospace">
              {t("现价 / EMA（绿） vs SMA50 生命线（灰）", "Price / EMA (Green) vs SMA50 Anchor (Gray)")}
            </text>
          </svg>
        </div>
      );

    case "xs_momentum":
      return (
        <div className="tech-visual-box">
          <div className="tech-pipeline-row mono">
            <span className="badge badge-neutral">{t("Top20 成交额币池", "Top20 Vol Pool")}</span>
            <span>→</span>
            <span className="badge badge-blue">{t("7d/14d/30d 风险调权排名", "7d/14d/30d Risk-Adj Rank")}</span>
            <span>→</span>
            <span className="badge badge-ok">{t("Top K 持仓 + BTC 闸门", "Top K + BTC Gate")}</span>
          </div>
          <div className="text-muted mono" style={{ fontSize: 11, marginTop: 6 }}>
            {t(
              "对照检验：200 次随机选币对比 → p < 0.05 代表真 Alpha，非纯靠牛市 Beta",
              "Control test: 200 random picks -> p < 0.05 confirms true Alpha over bull Beta",
            )}
          </div>
        </div>
      );

    case "sharpe_calmar":
      return (
        <div className="tech-visual-box">
          <svg viewBox="0 0 360 74" className="tech-svg" role="img" aria-label={t("高夏普平稳曲线对比高回撤曲线", "High Sharpe vs deep drawdown curves")}>
            <polyline
              points="16,58 75,50 135,44 195,35 255,26 336,16"
              fill="none"
              stroke="#137a4b"
              strokeWidth="2.4"
              className="tech-draw-line"
            />
            <polyline
              points="16,58 75,26 135,62 195,20 255,54 336,16"
              fill="none"
              stroke="#c50000"
              strokeWidth="1.6"
              strokeDasharray="4 3"
            />
            <text x="16" y="15" fontSize="10" fontWeight="600" fill="#137a4b" fontFamily="monospace">
              {t("绿线: Sharpe 2.0 / MaxDD -12% (拿得住)", "Green: Sharpe 2.0 / MaxDD -12% (Smooth)")}
            </text>
            <text x="16" y="70" fontSize="10" fill="#c50000" fontFamily="monospace">
              {t("红虚线: 同收益但 MaxDD -48% (Calmar 极低)", "Red dashed: Same end return, MaxDD -48% (Poor Calmar)")}
            </text>
          </svg>
        </div>
      );
  }
}
