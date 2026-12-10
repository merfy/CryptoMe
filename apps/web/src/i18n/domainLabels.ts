import type { OverviewResponse, ToneKind } from "../types";
import type { Locale } from "./index";
import { toTraditional } from "./zhToTw";

function zhOut(locale: Locale, zh: string): string {
  return locale === "zh-TW" ? toTraditional(zh) : zh;
}

export function localizeProjectTitle(
  locale: Locale,
  projectId: string,
  fallbackTitle: string,
): string {
  if (locale !== "en") return zhOut(locale, fallbackTitle);
  switch (projectId) {
    case "momentum-scanner":
      return "Strong Momentum Scan";
    case "funding-carry":
      return "Funding Carry";
    case "single-coin-ta":
      return "Single-Coin TA";
    case "tsmom-ensemble":
      return "TSMOM Ensemble";
    case "xs-momentum":
      return "XS Momentum";
    default:
      return fallbackTitle;
  }
}

export function localizeStrategyName(
  locale: Locale,
  strategyId: string,
  fallbackName: string,
): string {
  if (locale !== "en") return zhOut(locale, fallbackName);
  switch (strategyId) {
    case "donchian_v01":
      return "Daily Donchian Breakout";
    case "price_action_v02":
      return "Brando Defense Level";
    case "tsmom_ensemble_v1":
      return "Multi-Horizon TSMOM";
    case "xs_momentum_v1":
      return "Cross-Sectional Rotation";
    case "ross_crypto_6":
      return "Ross Crypto 6 Momentum";
    default:
      return fallbackName;
  }
}

export function localizeTrendLabel(locale: Locale, label: string): string {
  if (locale !== "en") return zhOut(locale, label);
  switch (label) {
    case "多头排列":
      return "Bullish Stack";
    case "反弹修复":
      return "Recovering";
    case "多头回踩":
      return "Pullback";
    case "空头压制":
      return "Bearish";
    case "趋势未知":
      return "Unknown";
    default:
      return label;
  }
}

export function localizeTier(locale: Locale, tier: string | null | undefined): string {
  const val = tier || "未入选";
  if (locale !== "en") return zhOut(locale, val);
  switch (val) {
    case "强势候选":
      return "Strong";
    case "观察候选":
      return "Watch";
    case "未入选":
      return "Unranked";
    default:
      return val;
  }
}

export function localizeDataQuality(locale: Locale, q: string | null | undefined): string {
  const val = q || "";
  if (locale !== "en") return zhOut(locale, val);
  if (val === "正常") return "OK";
  if (val === "映射未知") return "Unmapped";
  if (val.includes("映射")) return "Mapping Issue";
  if (val.includes("不足")) return "Partial Data";
  return val || "Issue";
}

export function localizeFngLabel(
  locale: Locale,
  value: number | null | undefined,
  fallback: string,
): string {
  if (locale !== "en") return zhOut(locale, fallback);
  if (value !== null && value !== undefined) {
    if (value <= 20) return "Extreme Fear";
    if (value <= 40) return "Fear";
    if (value < 60) return "Neutral";
    if (value < 80) return "Greed";
    return "Extreme Greed";
  }
  return fallback;
}

export function localizeAltSeasonLabel(
  locale: Locale,
  idx90: number | null | undefined,
  idx30: number | null | undefined,
  fallback: string,
): string {
  if (locale !== "en") return zhOut(locale, fallback);
  const v = idx90 ?? idx30;
  if (v === null || v === undefined) return "No Sample";
  if (v >= 75) return "Altcoin Season";
  if (v <= 25) return "Bitcoin Season";
  return "Balanced Rotation";
}

export function localizeOiQuadrant<T extends ToneKind | string = ToneKind>(
  locale: Locale,
  quad: { code: string; label: string; tone: T; meaning: string },
): { code: string; label: string; tone: T; meaning: string } {
  if (locale !== "en") {
    return {
      ...quad,
      label: zhOut(locale, quad.label),
      meaning: zhOut(locale, quad.meaning),
    };
  }
  switch (quad.code) {
    case "long_build":
      return {
        ...quad,
        label: "Price↑ OI↑ · Long Build",
        meaning: "Price rising with expanding open interest; fresh longs actively entering.",
      };
    case "short_cover":
      return {
        ...quad,
        label: "Price↑ OI↓ · Short Cover",
        meaning: "Rally with shrinking open interest, driven mainly by short covering; needs spot follow-through.",
      };
    case "short_build":
      return {
        ...quad,
        label: "Price↓ OI↑ · Short Build",
        meaning: "Decline accompanied by rising OI; fresh shorts aggressively pressing lower.",
      };
    case "long_unwind":
      return {
        ...quad,
        label: "Price↓ OI↓ · Long Unwind",
        meaning: "Deleveraging sell-off as longs stop out or liquidate; selling pressure gradually clears.",
      };
    default:
      return {
        ...quad,
        label: "Insufficient Data",
        meaning: "Missing 24h price or open interest delta.",
      };
  }
}

export function localizeDivergence<T extends ToneKind | string = ToneKind>(
  locale: Locale,
  div: { label: string; tone: T; summary: string },
): { label: string; tone: T; summary: string } {
  if (locale !== "en") {
    return {
      ...div,
      label: zhOut(locale, div.label),
      summary: zhOut(locale, div.summary),
    };
  }
  switch (div.label) {
    case "大户更偏多":
      return {
        ...div,
        label: "Whales Net Long",
        summary: "Top-trader position L/S significantly exceeds global account L/S; smart money skews bullish.",
      };
    case "大户防守/偏空":
      return {
        ...div,
        label: "Whales Defensive / Short",
        summary: "Retail accounts lean long while top traders stay defensive; watch for crowded pullback.",
      };
    case "散户追多偏挤":
      return {
        ...div,
        label: "Retail Long Crowded",
        summary: "Global long accounts are crowded without whale confirmation; beware liquidation wicks.",
      };
    case "多空结构均衡":
      return {
        ...div,
        label: "Balanced Positioning",
        summary: "Top trader and global account positioning are aligned with minimal divergence.",
      };
    default:
      return {
        ...div,
        label: "Insufficient Data",
        summary: "Missing L/S positioning comparison data.",
      };
  }
}

export function localizeRegime(
  locale: Locale,
  regime: OverviewResponse["regime"],
): OverviewResponse["regime"] {
  if (locale !== "en") {
    return {
      ...regime,
      label: zhOut(locale, regime.label),
      summary: zhOut(locale, regime.summary),
      factors: regime.factors.map((f) => ({
        ...f,
        label: zhOut(locale, f.label),
        reading: zhOut(locale, f.reading),
        detail: zhOut(locale, f.detail),
      })),
      action_hints: regime.action_hints.map((h) => ({
        ...h,
        text: zhOut(locale, h.text),
        route_label: zhOut(locale, h.route_label),
      })),
    };
  }

  const labelMap: Record<string, { label: string; summary: string }> = {
    bull_trend: {
      label: "Bullish Tailwind",
      summary: "Trend structure, breadth, and capital flows align upward; favor volume breakouts and strong leaders.",
    },
    constructive: {
      label: "Constructive Tilt",
      summary: "Mildly bullish backdrop with mixed sub-factors; select high-relative-strength leaders and control leverage.",
    },
    defensive: {
      label: "Defensive Risk-Off",
      summary: "Weak trend and breadth with risk-off flows; avoid chasing rallies and focus on risk limits or carry.",
    },
    risk_off: {
      label: "Defensive Risk-Off",
      summary: "Weak trend and breadth with risk-off flows; avoid chasing rallies and focus on risk limits or carry.",
    },
    panic_watch: {
      label: "Panic / Bottoming",
      summary: "Price structure is pressured while sentiment hits extreme fear; avoid chasing shorts, await confirmation or carry hedge.",
    },
    bear_fear: {
      label: "Bearish / Extreme Fear",
      summary: "Price structure is pressured while sentiment hits extreme fear; avoid chasing shorts, await confirmation or hedge.",
    },
    range_chop: {
      label: "Range / Mixed",
      summary: "Bull and bear factors offset without clear direction; trade range levels, await breakouts, or harvest carry.",
    },
  };

  const factorLabelMap: Record<string, string> = {
    btc_trend: "BTC Trend Structure",
    breadth: "Market Breadth",
    liquidity: "Liquidity & US Spot",
    leverage: "Leverage Health",
    sentiment: "Sentiment Extreme",
    stablecoins: "Stablecoin Liquidity",
    funding: "Perp Funding",
    fear_greed: "Sentiment (F&G)",
  };

  function translateFactorReading(key: string, raw: string): string {
    if (key === "btc_trend") {
      if (raw.includes("站稳 SMA50 & SMA200 上方")) return "Above SMA50 & SMA200";
      if (raw.includes("站上 SMA50") && raw.includes("SMA200 下方")) return "Above SMA50 · Below SMA200";
      if (raw.includes("跌破 SMA50") && raw.includes("SMA200")) return "Below SMA50 · Above SMA200";
      if (raw.includes("位于 SMA50 & SMA200 下方")) return "Below SMA50 & SMA200";
      if (raw.includes("样本不足")) return "Insufficient Daily Data";
      return localizeTrendLabel("en", raw);
    }
    if (key === "breadth") {
      const m = raw.match(/([\d.]+)%/);
      const pct = m ? m[1] : "";
      if (raw.startsWith("普涨")) return `Broad Rally (${pct}% Adv)`;
      if (raw.startsWith("偏强分化")) return `Constructive Split (${pct}% Adv)`;
      if (raw.startsWith("偏弱分化")) return `Weak Split (${pct}% Adv)`;
      if (raw.startsWith("普跌防守")) return `Broad Sell-off (${pct}% Adv)`;
      if (raw.includes("未就绪")) return "Breadth Pending";
      return m ? `${pct}% Adv` : raw;
    }
    if (key === "liquidity" || key === "stablecoins") {
      if (raw.includes("增量买盘偏强")) return "Strong Incremental Bids";
      if (raw.includes("活水温和流入")) return "Mild Liquidity Inflow";
      if (raw.includes("资金边际流出")) return "Marginal Outflow";
      if (raw.includes("资金流向中性")) return "Neutral Capital Flow";
      if (raw.includes("未就绪")) return "Data Pending";
      return raw;
    }
    if (key === "leverage" || key === "funding") {
      const m = raw.match(/\(([^)]+)\)/);
      const val = m ? ` (${m[1]})` : "";
      if (raw.startsWith("多头费率偏高")) return `High Long Funding${val}`;
      if (raw.startsWith("负费率")) return `Negative Funding${val}`;
      if (raw.startsWith("费率健康")) return `Healthy Funding${val}`;
      if (raw.includes("未就绪")) return "Derivatives Pending";
      return raw;
    }
    if (key === "sentiment" || key === "fear_greed") {
      if (raw.includes("未就绪")) return "Sentiment Pending";
      const m = raw.match(/(\d+)/);
      const val = m ? ` (${m[1]})` : "";
      if (raw.startsWith("极度恐惧")) return `Extreme Fear${val}`;
      if (raw.startsWith("极度贪婪")) return `Extreme Greed${val}`;
      if (raw.startsWith("情绪偏贪婪")) return `Greed Tilt${val}`;
      if (raw.startsWith("情绪恐惧")) return `Fear${val}`;
      if (raw.startsWith("情绪中性")) return `Neutral${val}`;
      return m ? `${m[1]} · ${localizeFngLabel("en", Number(m[1]), raw)}` : raw;
    }
    return raw;
  }

  function translateFactorDetail(key: string, raw: string): string {
    if (key === "btc_trend") {
      if (raw.startsWith("偏离50日")) {
        return raw.replace("偏离50日", "vs 50d").replace("200日", "200d");
      }
      const mUp = raw.match(/^50日上方\s*([^\s，,]+)[，,]关注200日阻力$/);
      if (mUp) return `50d ${mUp[1]} · watch 200d resistance`;
      const mPb = raw.match(/关注200日\s*([^\s支]+)\s*支撑/);
      if (mPb) return `Mid-term pullback · watch 200d ${mPb[1]} support`;
      if (raw.includes("缓存")) return "Populate local 1d kline cache";
      return "BTC spot price vs SMA50 & SMA200";
    }
    if (key === "breadth") {
      const m = raw.match(/涨幅>5%\s*家数\s*(\d+)\s*个/);
      if (m) {
        return raw.includes("风险偏好扩散")
          ? `${m[1]} pairs >+5% · risk-on broadening`
          : `${m[1]} pairs >+5%`;
      }
      if (raw.includes("结构性行情")) return "Selective rotation · avoid chasing";
      if (raw.includes("承压")) return "Most pairs pressured · stay light";
      if (raw.includes("等待")) return "Awaiting Binance spot ticker feed";
      return "24h advancers % across active USDT pairs";
    }
    if (key === "liquidity" || key === "stablecoins") {
      if (raw.includes("暂缺")) return "Stablecoin cap & Coinbase premium unavailable";
      return raw
        .replace(/稳定币7d/g, "Stables 7d")
        .replace(/CB溢价/g, "CB Prem")
        .replace(/CB平水/g, "CB Flat");
    }
    if (key === "leverage" || key === "funding") {
      if (raw.includes("等待")) return "Awaiting Binance perp feed";
      if (raw.includes("多杀多")) return "High long carry cost · watch long squeeze";
      if (raw.includes("空头付费")) return "Shorts paying · squeeze upside";
      return raw
        .replace(/OI正常/g, "OI Normal")
        .replace(/主动买卖比/g, "Taker B/S");
    }
    if (key === "sentiment" || key === "fear_greed") {
      if (raw.includes("暂缺")) return "Alternative.me feed unavailable";
      if (raw.includes("接近冰点")) return "Near sentiment trough · watch rebound after flush";
      if (raw.includes("过热")) return "Overheated sentiment · tighten profit protection";
      if (raw.includes("偏好活跃")) return "Active risk appetite · trend tailwind intact";
      if (raw.includes("观望情绪")) return "Cautious mood · wait for volume confirmation";
      if (raw.includes("扭曲")) return "No extreme sentiment distortion";
      return "Contrarian crypto fear & greed sentiment gauge";
    }
    return raw;
  }

  const mapped = labelMap[regime.code] ?? labelMap.range_chop;
  return {
    ...regime,
    label: mapped.label,
    summary: mapped.summary,
    factors: regime.factors.map((f) => ({
      ...f,
      label: factorLabelMap[f.key] ?? f.label,
      reading: translateFactorReading(f.key, f.reading),
      detail: translateFactorDetail(f.key, f.detail),
    })),
    action_hints: regime.action_hints.map((h) => ({
      ...h,
      text:
        h.route === "/scanner"
          ? regime.code === "bull_trend" || regime.code === "constructive"
            ? "Screen volume breakouts & momentum leaders"
            : "Use Strong Momentum Scan vetoes to filter false breakouts"
          : "Monitor perp funding & basis for 1x Delta-neutral carry",
      route_label:
        h.route === "/scanner"
          ? regime.code === "bull_trend" || regime.code === "constructive"
            ? "Open Momentum Scan"
            : "Check Scan Filters"
          : "Open Funding Carry",
    })),
  };
}

export function localizeNewsCategory(
  locale: Locale,
  categoryKey: string,
  fallbackLabel: string,
): string {
  if (locale !== "en") return zhOut(locale, fallbackLabel);
  switch (categoryKey) {
    case "macro":
      return "Macro";
    case "etf":
      return "ETF / Inst.";
    case "regulation":
      return "Regulation";
    case "security":
      return "Security";
    case "exchange":
      return "Exchange";
    case "market":
      return "Market";
    default:
      return fallbackLabel;
  }
}

export function localizeCarrySignal(locale: Locale, signal: string): string {
  if (locale !== "en") return zhOut(locale, signal);
  if (signal === "建仓" || signal.includes("做空吃息") || signal.includes("可建") || signal.includes("Carry")) {
    return "Enter Carry";
  }
  if (signal.includes("持有")) return "Hold Carry";
  if (signal.includes("平仓") || signal.includes("观望") || signal.includes("退出") || signal.includes("枯竭")) {
    return "Exit / Flat";
  }
  if (signal === "无数据") return "No Data";
  return "Watch";
}

export function localizeCongestion(locale: Locale, text: string): string {
  if (locale !== "en") return zhOut(locale, text);
  if (text.includes("多头") && (text.includes("极度") || text.includes("过热"))) return "Extreme Long Crowding";
  if (text.includes("空头") && (text.includes("极度") || text.includes("贴水"))) return "Extreme Short Crowding";
  if (text.includes("偏多正费率") || text.includes("偏热")) return "Positive Funding Tilt";
  if (text === "中性" || text.includes("正常") || text.includes("温和")) return "Neutral";
  if (text === "未知") return "Unknown";
  return text;
}

export function localizePortfolioRiskLabel(locale: Locale, label: string | null | undefined): string {
  const val = label || "";
  if (locale !== "en") return zhOut(locale, val);
  switch (val) {
    case "高同涨同跌风险":
      return "High Co-Movement Risk";
    case "中等分散":
      return "Moderate Diversification";
    case "分散度良好":
      return "Well Diversified";
    case "样本不足":
      return "Insufficient Sample";
    default:
      return val;
  }
}

export function localizePortfolioReason(locale: Locale, reason: string | null | undefined): string {
  const val = reason || "";
  if (!val) return "";
  if (locale !== "en") return zhOut(locale, val);
  if (val.includes("至少需要 2 个")) {
    return "At least 2 pairs with local daily klines are required for correlation checkup.";
  }
  const m = val.match(/仅\s*(\d+)\s*天.*至少需要\s*(\d+)\s*天/);
  if (m) {
    return `Insufficient overlapping trading days (only ${m[1]}d; at least ${m[2]}d required).`;
  }
  return val;
}

export function localizeAlertPreview(locale: Locale, text: string | null | undefined): string {
  const val = text || "";
  if (!val) return "";
  if (locale !== "en") return zhOut(locale, val);

  const regimeMap: Record<string, string> = {
    顺势偏多: "Bullish Tailwind",
    偏多震荡: "Constructive Tilt",
    空头防守: "Defensive Risk-Off",
    恐慌寻底: "Panic / Bottoming",
    震荡分化: "Range / Mixed",
    未知: "Unknown",
  };
  const fngMap: Record<string, string> = {
    极度恐惧: "Extreme Fear",
    恐惧: "Fear",
    中性: "Neutral",
    贪婪: "Greed",
    极度贪婪: "Extreme Greed",
  };

  return val
    .split("\n")
    .map((line) => {
      if (line.startsWith("【CryptoMe 市场简报】")) {
        const m = line.match(/方向：([^（(]+)[（(]([^）)]+)[）)]/);
        if (m) {
          const rLbl = regimeMap[m[1].trim()] ?? m[1].trim();
          return `[CryptoMe Market Brief] Regime: ${rLbl} (${m[2]})`;
        }
        return line.replace("【CryptoMe 市场简报】", "[CryptoMe Market Brief] ");
      }
      if (line.startsWith("情绪：")) {
        let out = line
          .replace("情绪：恐惧贪婪", "Sentiment: Fear & Greed")
          .replace("CB溢价", "CB Prem");
        for (const [zh, en] of Object.entries(fngMap)) {
          out = out.replace(`（${zh}）`, ` (${en})`);
        }
        return out;
      }
      if (line.startsWith("自选跟踪：")) {
        return line.replace("自选跟踪：", "Watchlist: ").replace("暂无", "None");
      }
      return line;
    })
    .join("\n");
}

export function localizeAlertDetail(locale: Locale, detail: string | null | undefined): string {
  const val = detail || "";
  if (!val) return "";
  if (locale !== "en") return zhOut(locale, val);
  if (val.includes("未配置 CRYPTOME_TELEGRAM_BOT_TOKEN")) {
    return "Server missing CRYPTOME_TELEGRAM_BOT_TOKEN configuration.";
  }
  if (val.includes("请填写 Telegram Chat ID")) return "Please enter your Telegram Chat ID.";
  if (val === "Telegram 推送成功") return "Telegram test alert sent.";
  if (val === "Webhook 推送成功") return "Webhook test alert sent.";
  if (val.includes("http/https Webhook")) return "Please enter a valid http/https Webhook URL.";
  if (val.startsWith("Telegram 返回 HTTP")) return val.replace("Telegram 返回 HTTP", "Telegram returned HTTP");
  if (val.startsWith("Telegram 发送失败:")) return val.replace("Telegram 发送失败:", "Telegram delivery failed:");
  if (val.startsWith("Webhook 返回 HTTP")) return val.replace("Webhook 返回 HTTP", "Webhook returned HTTP");
  if (val.startsWith("Webhook 发送失败:")) return val.replace("Webhook 发送失败:", "Webhook delivery failed:");
  return val;
}

export function localizeScannerCondition(
  locale: Locale,
  cond: { key: string; label: string; threshold_text: string },
): { label: string; threshold_text: string } {
  if (locale !== "en") {
    return {
      label: zhOut(locale, cond.label),
      threshold_text: zhOut(locale, cond.threshold_text),
    };
  }
  const labelMap: Record<string, string> = {
    change_24h_pct: "24h Gain",
    rvol_50: "RVOL50",
    market_cap_usd: "Circulating MCap",
    quote_volume_24h_usd: "24h Volume",
    rel_strength_pp: "RS vs BTC",
  };
  return {
    label: labelMap[cond.key] ?? (cond.label === "24h涨幅" ? "24h Gain" : cond.label),
    threshold_text: cond.threshold_text.replace(/\s*个百分点/g, " pp"),
  };
}

export function localizeQuickCheckLabel(locale: Locale, label: string): string {
  if (locale !== "en") return zhOut(locale, label);
  if (label.includes("24h 成交额")) return label.replace("24h 成交额", "24h Volume");
  if (label.includes("站上 50 日均线")) return "Above SMA50";
  if (label.includes("7 日跑赢 BTC")) return "7d Outperforms BTC";
  return label;
}

export function localizeVetoDetail(locale: Locale, detail: string): string {
  if (!detail || locale !== "en") return zhOut(locale, detail);

  const distMap: Record<string, string> = {
    上影: "Upper Wick",
    爆量滞涨: "Volume Stall",
    假突破: "Fake Breakout",
    现货买盘背离: "Spot Bid Divergence",
  };

  if (detail === "缺少解锁日历数据") return "Missing unlock calendar feed";
  if (detail === "缺少多交易所成交量来源") return "Missing multi-exchange volume breakdown";
  if (detail === "缺少盘口深度数据") return "Missing orderbook depth snapshot";
  if (detail === "价差与滑点均在阈值内") return "Spread & slippage within thresholds";
  if (detail === "缺少足够的历史 K 线") return "Insufficient historical klines";
  if (detail === "缺少合约 OI / 资金费率数据") return "Missing futures OI / funding data";
  if (detail === "未接入安全事件源") return "Security incident feed not connected";
  if (detail === "无未解决的安全事件") return "No unresolved security incidents";
  if (detail === "催化级别未知") return "Catalyst tier unknown";
  if (detail === "关键数据齐全") return "Key data fields complete";

  let m = detail.match(/^未来7天解锁\s*([^\s]+)\s*流通量（阈值\s*([^）]+)）$/);
  if (m) return `7d unlock ${m[1]} of float (limit ${m[2]})`;

  m = detail.match(/^30天累计解锁\s*([^\s]+)\s*流通量（阈值\s*([^）]+)）$/);
  if (m) return `30d unlock ${m[1]} of float (limit ${m[2]})`;

  m = detail.match(/^7天\s*([^\s/]+)\s*\/\s*30天\s*(.+)$/);
  if (m) return `7d ${m[1]} / 30d ${m[2]}`;

  m = detail.match(/^盘口吃不下\s*([\d,]+)\s*USDT/);
  if (m) return `Orderbook depth < ${m[1]} USDT target`;

  m = detail.match(/^命中\s*(\d+)\s*项(?:：(.+))?$/);
  if (m) {
    const items = m[2]
      ? m[2]
          .split("、")
          .map((it) => distMap[it.trim()] ?? it.trim())
          .join(", ")
      : "";
    return items ? `Triggered ${m[1]}: ${items}` : `Triggered ${m[1]}`;
  }

  if (detail.startsWith("缺失：")) {
    return `Missing: ${detail
      .slice(3)
      .replace(/、/g, ", ")
      .replace(/CoinGecko\s*映射/g, "CoinGecko mapping")
      .replace(/流通市值/g, "Circulating MCap")
      .replace(/关键字段/g, "key fields")}`;
  }

  let out = detail
    .replace(/可信成交占比\s*/g, "Trusted Vol ")
    .replace(/低质量平台占比\s*/g, "Low-Qual Vol ")
    .replace(/买卖价差\s*/g, "Spread ")
    .replace(/计划仓位滑点\s*/g, "Slippage ")
    .replace(/24h OI\s*/g, "24h OI ")
    .replace(/且\s*8h 资金费率\s*/g, " & 8h Funding ")
    .replace(/[，,]\s*8h 资金费率\s*/g, ", 8h Funding ")
    .replace(/催化级别\s*/g, "Catalyst ")
    .replace(/且\s*(\d+)\s*个异常结构/g, "& $1 structural anomalies")
    .replace(/[，,]\s*异常结构\s*(\d+)\s*个/g, ", $1 structural anomalies")
    .replace(/（阈值\s*/g, " (limit ")
    .replace(/）/g, ")")
    .replace(/[，,]\s*/g, ", ");
  return out;
}

export function localizeBinding(locale: Locale, binding: string | null | undefined): string {
  const val = binding || "";
  if (locale !== "en") return zhOut(locale, val);
  switch (val) {
    case "风险预算":
      return "Risk Budget";
    case "单币上限":
      return "Single-Coin Cap";
    case "盘口上限":
      return "Liquidity Cap";
    case "组合已满":
      return "Portfolio Full";
    default:
      return val;
  }
}

export function localizeTrancheLabel(locale: Locale, label: string): string {
  if (locale !== "en") return zhOut(locale, label);
  if (label === "市价") return "Market";
  const m = label.match(/^挂\s*(.+)$/);
  if (m) return `Limit ${m[1]}`;
  return label;
}

export function localizeGate(
  locale: Locale,
  gate: { name: string; detail: string },
): { name: string; detail: string } {
  if (locale !== "en") {
    return {
      name: zhOut(locale, gate.name),
      detail: zhOut(locale, gate.detail),
    };
  }

  let name = gate.name;
  let detail = gate.detail;

  // Gate names
  if (/^全样本净 CAGR/.test(name)) name = name.replace("全样本净 CAGR", "Full-Sample Net CAGR");
  else if (/^全样本净 Sharpe/.test(name)) name = name.replace("全样本净 Sharpe", "Full-Sample Net Sharpe");
  else if (/^最大回撤/.test(name)) name = name.replace("最大回撤", "Max Drawdown");
  else if (/折为正$/.test(name)) {
    const m = name.match(/(\d+\/\d+)/);
    name = m ? `≥ ${m[1]} Positive Folds` : "Positive Folds Threshold";
  } else if (name.includes("无条件全池等权 Carry")) name = "Beats Unconditional EW Carry";
  else if (name.includes("循环随机择时")) {
    const m = name.match(/(\d+)\s*次.*?\(([^)]+)\)/);
    name = m ? `Beats EW & ${m[1]} Random Timings (${m[2]})` : "Beats EW & Random Timing Control";
  } else if (name.includes("随机选币对照")) {
    const m = name.match(/(\d+)\s*次.*?\(([^)]+)\)/);
    name = m ? `Beats ${m[1]} Random Selections w/ BTC Gate (${m[2]})` : "Beats Random Selection Control";
  } else if (name.includes("剔除最佳自然年")) name = "CAGR > 0% Ex-Best Year";
  else if (name.includes("test 期望为正")) name = "≥4/5 Folds OOS Expectancy > 0";
  else if (name.includes("合并 test PF")) name = "Pooled OOS PF ≥ 1.15";
  else if (name.includes("扣 0.3pp 成本")) name = "Net Return > 0 After 0.3pp Cost";
  else if (name.includes("选中同一格参数")) name = "≥4/5 Folds Pick Same Params";
  else if (name.includes("显著优于随机入场")) name = "Beats Random Entry (p < 0.05)";
  else if (name.startsWith("交易数")) name = name.replace("交易数", "Trades");
  else if (name.includes("净期望 > 0")) name = "Net Exp > 0 & PF ≥ 1.15";
  else if (name.includes("随机水平位")) name = "Random Level Control p ≤ 0.05";
  else if (name.includes("随机入场")) name = "Random Entry Control p ≤ 0.05";

  // Gate details
  detail = detail
    .replace(/策略 Sharpe/g, "Strategy Sharpe")
    .replace(/策略/g, "Strategy")
    .replace(/vs 基准/g, "vs Benchmark")
    .replace(/vs EW/g, "vs EW")
    .replace(/vs 对照均值/g, "vs Control Mean")
    .replace(/对照 p=/g, "Ctrl p=")
    .replace(/固定池/g, "Fixed Pool")
    .replace(/全缓存池/g, "Full Cache")
    .replace(/全池/g, "Full Pool")
    .replace(/R\/笔/g, "R/trade")
    .replace(/折为正/g, "Folds Positive")
    .replace(/折落在同一格/g, "Folds Same Cell")
    .replace(/折/g, "Folds");

  return { name, detail };
}

export function localizeStrategySummary(
  locale: Locale,
  strategyId: string,
  fallback: string,
): string {
  if (locale !== "en") return zhOut(locale, fallback);
  switch (strategyId) {
    case "donchian_v01":
      return "SMA210 uptrend filter + 20d Donchian breakout + 2x/3x ATR trailing stop. 3/5 OOS folds positive, 2/5 param stability — failed full 5 pre-registered gates.";
    case "price_action_v02":
      return "7-day / 1-ATR independent defense levels. Failed to beat random levels on both pools; kept strictly as research reference.";
    case "funding_carry_v1":
      return "15-perp universe entering/exiting by 3d/7d annualized funding gates; 50% spot long + 50% 1x perp short Delta-neutral carry.";
    case "tsmom_ensemble_v1":
      return "Equal-weighted EMA(8/24, 16/48, 32/96, 64/192) ensemble + 20d volatility-target sizing across dynamic Top15 volume pairs.";
    case "xs_momentum_v1":
      return "Weekly cross-sectional 7d/14d/30d risk-adjusted momentum Top4 rotation with BTC SMA50/200 exposure gate.";
    case "ross_crypto_6":
      return "6-criterion Ross spot momentum scan + 8 three-state vetoes + risk-budgeted multi-tranche entry planner.";
    default:
      return fallback;
  }
}

export function localizeTaRegimeState(locale: Locale, state: string | null | undefined): string {
  const val = state || "";
  if (!val) return "";
  if (locale !== "en") return zhOut(locale, val);
  switch (val) {
    case "上升":
      return "Uptrend";
    case "下跌":
      return "Downtrend";
    case "震荡":
      return "Ranging";
    case "未知":
      return "Unknown";
    case "未触发结构":
      return "No Active Setup";
    default:
      if (val.startsWith("BTC趋势向上")) {
        return val
          .replace("BTC趋势向上", "BTC Uptrend")
          .replace(/[，,]\s*标的已延伸\s*/, " · Extended ");
      }
      if (val.startsWith("BTC趋势走平/转弱")) {
        return val
          .replace("BTC趋势走平/转弱", "BTC Flat / Weak")
          .replace(/[，,]\s*标的已延伸\s*/, " · Extended ");
      }
      if (val === "未启用BTC过滤") return "BTC Filter Off";
      return val;
  }
}

export function localizeTaNote(locale: Locale, note: string): string {
  if (!note || locale !== "en") return zhOut(locale, note);

  let m = note.match(/^已收盘日线\s*(\d+)\s*根（门槛\s*(\d+)）$/);
  if (m) return `Closed daily bars: ${m[1]} (min ${m[2]})`;

  m = note.match(/^MA(\d+)\s*的\s*(\d+)\s*日斜率为\s*([^\s]+)$/);
  if (m) return `MA${m[1]} ${m[2]}d slope: ${m[3]}`;

  m = note.match(/^MA(\d+)\s*还差\s*(\d+)\s*根/);
  if (m) return `Need ${m[2]} more bars for MA${m[1]}`;

  m = note.match(/^状态为「([^」]+)」，只做上升段$/);
  if (m) return `Regime is ${localizeTaRegimeState("en", m[1])} — uptrend long only`;

  m = note.match(/^通道上沿\s*([^\s]+)\s*=\s*max\(high\[([^\]]+)\]\)/);
  if (m) return `Upper channel ${m[1]} = max(high[${m[2]}]) (excl. current bar)`;

  m = note.match(/^ATR(\d+)\(Wilder\)\s*([^\s]+)\s*→\s*初始止损\s*=\s*成交价\s*[−-]\s*([\d.]+)×ATR$/);
  if (m) return `ATR${m[1]}(Wilder) ${m[2]} → Initial Stop = Fill − ${m[3]}×ATR`;

  m = note.match(/^当前活跃水平位数量:\s*(\d+)$/);
  if (m) return `Active horizontal levels: ${m[1]}`;

  m = note.match(/^识别到\s*(\d+)\s*条活跃水平位/);
  if (m) return `Detected ${m[1]} active levels; awaiting close confirmation`;

  m = note.match(/^相对 BTC\s*(\d+)\s*日强度\s*([^\s（]+)(?:（只记录，不拦截）)?$/);
  if (m) return `RS vs BTC ${m[1]}d: ${m[2]} (logged only)`;

  m = note.match(/^状态\s*([^\s→]+)\s*→\s*(允许做多|不允许做多)$/);
  if (m) {
    return `Regime ${localizeTaRegimeState("en", m[1])} → ${m[2] === "允许做多" ? "Long allowed" : "Long disabled"}`;
  }

  if (note === "没有已收盘日线") return "No closed daily candles available";
  if (note.startsWith("相对 BTC 强度：")) return "RS vs BTC: insufficient aligned bars";
  if (note.includes("不是可分析的加密资产")) return "Excluded asset class (stablecoin / leveraged token / tokenized stock)";
  if (note.includes("第 ") && note.includes("回踩守住")) return note.replace(/第\s*(\d+)\s*根收盘突破，当前回踩守住/, "Breakout bar #$1 held on retest");
  if (note.includes("前一收盘在线下")) return "Reclaimed level on current close";

  return note
    .replace(/信号类型:\s*/g, "Signal: ")
    .replace(/水平位:\s*/g, "Level: ")
    .replace(/\(触碰\s*(\d+)\s*次\)/g, "($1 touches)")
    .replace(/目标位:\s*/g, "Target: ")
    .replace(/已收盘日线\s*/g, "Closed bars: ")
    .replace(/日线缺口\s*/g, "Data gap ")
    .replace(/算不出通道上沿/g, "insufficient bars for channel");
}

export function localizeXsBtcRegime(locale: Locale, regime: string | null | undefined): string {
  const val = regime || "-";
  if (val === "-" || locale !== "en") return zhOut(locale, val);
  if (val.startsWith("进攻")) return val.replace("进攻", "Risk-On");
  if (val.startsWith("防御")) return val.replace("防御", "Defensive");
  if (val.startsWith("熊市空仓")) return val.replace("熊市空仓", "Bear Cash");
  if (val === "未知") return "Unknown";
  return val;
}

export function localizeAuthProvider(
  locale: Locale,
  prov: { id: string; label: string; note: string; enabled: boolean },
): { label: string; note: string } {
  if (locale !== "en") {
    return {
      label: zhOut(locale, prov.label),
      note: zhOut(locale, prov.note),
    };
  }
  switch (prov.id) {
    case "email_otp":
      return {
        label: "Email Verification Code",
        note: prov.enabled
          ? "Works directly in mobile and desktop browsers"
          : "Local dev mode: preview code shown directly on screen",
      };
    case "google":
      return {
        label: "Google Account",
        note: prov.enabled ? "One-click OAuth sign-in" : "Requires CRYPTOME_GOOGLE_CLIENT_ID / SECRET",
      };
    case "github":
      return {
        label: "GitHub Account",
        note: prov.enabled ? "One-click developer OAuth sign-in" : "Requires CRYPTOME_GITHUB_CLIENT_ID / SECRET",
      };
    case "wechat":
      return {
        label: "WeChat QR",
        note: prov.enabled ? "WeChat Open Platform QR sign-in" : "Requires CRYPTOME_WECHAT_APP_ID / SECRET",
      };
    case "dev_login":
      return {
        label: "Local Dev Login",
        note: "Local development multi-user isolation testing only",
      };
    default:
      return { label: prov.label, note: prov.note };
  }
}
