import { Check, Copy, Download, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n";
import { localizeFngLabel, localizeRegime } from "../i18n/domainLabels";
import type { OverviewResponse } from "../types";
import { fmtPct, fmtPrice } from "../utils/format";

interface RegimeShareModalProps {
  open: boolean;
  onClose: () => void;
  data: OverviewResponse;
}

export function RegimeShareModal({ open, onClose, data }: RegimeShareModalProps) {
  const { locale, t, fmtTime } = useI18n();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [copied, setCopied] = useState(false);

  const localRegime = localizeRegime(locale, data.regime);
  const fngLabel = localizeFngLabel(
    locale,
    data.macro.fear_greed.value,
    data.macro.fear_greed.label_zh,
  );
  const cbBps = data.macro.coinbase_premium.btc.premium_bps;
  const cbLabel =
    cbBps === null
      ? t("暂不可用", "N/A")
      : cbBps >= 5
        ? t("美盘现货买盘主导", "US Spot Buying")
        : cbBps <= -5
          ? t("美盘现货抛压", "US Spot Selling")
          : t("基本平水", "Near Parity");

  useEffect(() => {
    if (!open || !canvasRef.current) return;
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const W = 760;
    const H = 440;
    const dpr = 2;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    ctx.scale(dpr, dpr);

    // Background
    ctx.fillStyle = "#171717";
    ctx.fillRect(0, 0, W, H);

    // Inner card
    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.roundRect(22, 22, W - 44, H - 44, 12);
    ctx.fill();

    // Header with V2-A Orbit Eye logo mark
    ctx.save();
    ctx.translate(44, 38);
    ctx.scale(22 / 64, 22 / 64);
    ctx.fillStyle = "#12151a";
    ctx.beginPath();
    ctx.roundRect(0, 0, 64, 64, 15.5);
    ctx.fill();
    ctx.fillStyle = "#f4f4f5";
    ctx.fill(new Path2D("M47.5 18.2A21 21 0 1 0 47.5 45.8A15.6 15.6 0 1 1 47.5 18.2Z"));
    ctx.fillStyle = "rgba(16, 185, 129, 0.72)";
    ctx.fill(new Path2D("M45.8 23.6A11.8 11.8 0 1 0 45.8 40.4A8.8 8.8 0 1 1 45.8 23.6Z"));
    ctx.fillStyle = "#10b981";
    ctx.beginPath();
    ctx.arc(43.5, 32, 6.4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.fill(new Path2D("M43.5 26.8C44 30.2 45.3 31.5 48.7 32C45.3 32.5 44 33.8 43.5 37.2C43 33.8 41.7 32.5 38.3 32C41.7 31.5 43 30.2 43.5 26.8Z"));
    ctx.restore();

    ctx.fillStyle = "#888888";
    ctx.font = "600 11px ui-monospace, monospace";
    ctx.fillText("CRYPTOME", 74, 53);

    ctx.textAlign = "right";
    ctx.fillText(fmtTime(data.updated_at), W - 44, 54);
    ctx.textAlign = "left";

    // Regime Title
    const toneColor =
      localRegime.tone === "pos"
        ? "#137a4b"
        : localRegime.tone === "neg"
          ? "#c50000"
          : "#ab570a";
    ctx.fillStyle = "#171717";
    ctx.font = "700 26px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText(`${t("市场方向：", "Regime: ")}${localRegime.label}`, 44, 92);

    ctx.fillStyle = toneColor;
    ctx.font = "700 18px ui-monospace, monospace";
    ctx.textAlign = "right";
    ctx.fillText(
      `${t("得分", "Score")} ${localRegime.score > 0 ? `+${localRegime.score}` : localRegime.score} / ${localRegime.max_score}`,
      W - 44,
      90,
    );
    ctx.textAlign = "left";

    // Summary line
    ctx.fillStyle = "#4d4d4d";
    ctx.font = "13px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText(
      locale === "en" ? localRegime.summary.slice(0, 96) : localRegime.summary.slice(0, 52),
      44,
      118,
    );

    // Divider
    ctx.strokeStyle = "#ebebeb";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(44, 134);
    ctx.lineTo(W - 44, 134);
    ctx.stroke();

    // BTC / ETH / FnG / CB boxes
    const btc = data.core_coins.find((c) => c.symbol === "BTCUSDT");
    const eth = data.core_coins.find((c) => c.symbol === "ETHUSDT");
    const cards = [
      {
        label: "BTC / USDT",
        val: btc?.price ? `$${fmtPrice(btc.price)}` : "-",
        sub: `24h ${fmtPct(btc?.change_24h_pct)}`,
      },
      {
        label: "ETH / USDT",
        val: eth?.price ? `$${fmtPrice(eth.price)}` : "-",
        sub: `24h ${fmtPct(eth?.change_24h_pct)}`,
      },
      {
        label: t("恐惧与贪婪", "FEAR & GREED"),
        val: `${data.macro.fear_greed.value ?? "-"}`,
        sub: fngLabel,
      },
      {
        label: t("CB 美盘溢价", "CB PREMIUM"),
        val:
          cbBps !== null
            ? `${cbBps > 0 ? "+" : ""}${cbBps.toFixed(1)} bps`
            : "-",
        sub: cbLabel,
      },
    ];

    const boxW = (W - 88 - 30) / 4;
    cards.forEach((c, idx) => {
      const x = 44 + idx * (boxW + 10);
      ctx.fillStyle = "#fafafa";
      ctx.strokeStyle = "#ebebeb";
      ctx.beginPath();
      ctx.roundRect(x, 150, boxW, 74, 8);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = "#888888";
      ctx.font = "600 10.5px ui-monospace, monospace";
      ctx.fillText(c.label, x + 12, 170);

      ctx.fillStyle = "#171717";
      ctx.font = "700 17px ui-monospace, monospace";
      ctx.fillText(c.val, x + 12, 194);

      ctx.fillStyle = "#4d4d4d";
      ctx.font = "11.5px -apple-system, BlinkMacSystemFont, sans-serif";
      ctx.fillText(c.sub.slice(0, 14), x + 12, 213);
    });

    // 5 Factors
    ctx.fillStyle = "#171717";
    ctx.font = "600 13px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText(t("五因子拆解", "5-Factor Breakdown"), 44, 254);

    localRegime.factors.forEach((f, idx) => {
      const y = 278 + idx * 24;
      ctx.fillStyle = "#4d4d4d";
      ctx.font = "12.5px -apple-system, BlinkMacSystemFont, sans-serif";
      ctx.fillText(`${f.label}${t("：", ": ")}${f.reading}`, 44, y);
      ctx.textAlign = "right";
      ctx.fillStyle = f.score > 0 ? "#137a4b" : f.score < 0 ? "#c50000" : "#666666";
      ctx.font = "700 12.5px ui-monospace, monospace";
      ctx.fillText(f.score > 0 ? `+${f.score}` : String(f.score), W - 44, y);
      ctx.textAlign = "left";
    });

    // Footer disclaimer
    ctx.fillStyle = "#888888";
    ctx.font = "11px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText(
      t(
        "CryptoMe Quant Workbench · 量化数据研究参考，不构成投资建议",
        "CryptoMe Quant Workbench · Research reference only, not financial advice",
      ),
      44,
      H - 36,
    );
  }, [open, data, locale]);

  if (!open) return null;

  function handleDownload() {
    if (!canvasRef.current) return;
    const link = document.createElement("a");
    link.download = `cryptome-compass-${new Date().toISOString().slice(0, 10)}.png`;
    link.href = canvasRef.current.toDataURL("image/png");
    link.click();
  }

  async function handleCopyText() {
    const btc = data.core_coins.find((c) => c.symbol === "BTCUSDT");
    const eth = data.core_coins.find((c) => c.symbol === "ETHUSDT");
    const text = [
      `${t("【CryptoMe 今日市场方向】", "[CryptoMe Market Regime] ")}${localRegime.label} (${localRegime.score > 0 ? `+${localRegime.score}` : localRegime.score}/${localRegime.max_score})`,
      `BTC $${fmtPrice(btc?.price)} (${fmtPct(btc?.change_24h_pct)}) | ETH $${fmtPrice(eth?.price)} (${fmtPct(eth?.change_24h_pct)})`,
      `${t("恐惧贪婪：", "Fear & Greed: ")}${data.macro.fear_greed.value ?? "-"} (${fngLabel}) | ${t("CB溢价：", "CB Premium: ")}${cbBps ?? "-"} bps`,
      localRegime.summary,
    ].join("\n");
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" style={{ maxWidth: 680 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <div className="page-eyebrow" style={{ marginBottom: 2 }}>
              SHAREABLE COMPASS CARD
            </div>
            <h2 style={{ margin: 0, fontSize: 17 }}>{t("分享今日市场方向卡", "Share Regime Card")}</h2>
          </div>
          <button className="btn btn-sm" onClick={onClose} aria-label={t("关闭", "Close")}>
            <X size={14} />
          </button>
        </div>

        <div className="share-canvas-wrap" style={{ margin: "12px 0" }}>
          <canvas ref={canvasRef} style={{ width: "100%", height: "auto", display: "block", borderRadius: 8 }} />
        </div>

        <div className="actions-row" style={{ justifyContent: "flex-end" }}>
          <button className="btn" onClick={() => void handleCopyText()}>
            {copied ? <Check size={14} /> : <Copy size={14} />}
            {copied ? t("已复制文字简报", "Brief Copied") : t("复制文字简报", "Copy Brief")}
          </button>
          <button className="btn btn-primary" onClick={handleDownload}>
            <Download size={14} />
            {t("下载 PNG 长图", "Download PNG")}
          </button>
        </div>
      </div>
    </div>
  );
}
