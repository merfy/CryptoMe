import { useId, useState } from "react";
import { useI18n } from "../i18n";
import type { MiniPricePoint } from "../types";
import { fmtPrice } from "../utils/format";

interface MiniPriceChartProps {
  points: MiniPricePoint[];
  positive: boolean;
  height?: number;
}

export function MiniPriceChart({ points, positive, height = 88 }: MiniPriceChartProps) {
  const { t } = useI18n();
  const gradId = useId();
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  if (!points || points.length < 2) {
    return (
      <div
        style={{
          height,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          color: "var(--mute)",
          border: "1px dashed var(--line)",
          borderRadius: 6,
          fontSize: 12,
        }}
      >
        {t("暂无迷你走势数据", "No sparkline data available")}
      </div>
    );
  }

  const width = 460;
  const padX = 4;
  const padY = 8;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  const closes = points.map((p) => p.close);
  const minVal = Math.min(...closes);
  const maxVal = Math.max(...closes);
  const span = maxVal - minVal || Math.max(maxVal * 0.01, 1);

  const coords = points.map((pt, idx) => {
    const x = padX + (idx / (points.length - 1)) * innerW;
    const y = padY + (1 - (pt.close - minVal) / span) * innerH;
    return { x, y, pt };
  });

  const linePath = coords
    .map((c, idx) => `${idx === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`)
    .join(" ");
  const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${(height - padY).toFixed(1)} L${coords[0].x.toFixed(1)},${(height - padY).toFixed(1)} Z`;

  const strokeColor = positive ? "#137a4b" : "#c50000";
  const openY = coords[0].y;
  const active = hoverIdx !== null && coords[hoverIdx] ? coords[hoverIdx] : null;

  const hoverTime = active
    ? new Date(active.pt.time * 1000).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";

  return (
    <div style={{ position: "relative", width: "100%", height }}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        style={{ width: "100%", height: "100%", display: "block", cursor: "crosshair" }}
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          if (rect.width <= 0) return;
          const relX = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
          const idx = Math.round(relX * (coords.length - 1));
          setHoverIdx(idx);
        }}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={strokeColor} stopOpacity="0.22" />
            <stop offset="100%" stopColor={strokeColor} stopOpacity="0.01" />
          </linearGradient>
        </defs>
        <line
          x1={padX}
          y1={openY}
          x2={width - padX}
          y2={openY}
          stroke="#d4d4d4"
          strokeWidth="1"
          strokeDasharray="3 3"
        />
        <path d={areaPath} fill={`url(#${gradId})`} />
        <path d={linePath} fill="none" stroke={strokeColor} strokeWidth="1.8" strokeLinejoin="round" />
        {active && (
          <>
            <line
              x1={active.x}
              y1={padY}
              x2={active.x}
              y2={height - padY}
              stroke="#888888"
              strokeWidth="1"
              strokeDasharray="2 2"
            />
            <circle cx={active.x} cy={active.y} r="3.5" fill={strokeColor} stroke="#ffffff" strokeWidth="1.5" />
          </>
        )}
      </svg>
      {active && (
        <div
          className="mono"
          style={{
            position: "absolute",
            top: 2,
            right: 4,
            background: "rgba(255,255,255,0.94)",
            border: "1px solid var(--line)",
            borderRadius: 4,
            padding: "1px 6px",
            fontSize: 11,
            color: "var(--ink)",
            pointerEvents: "none",
          }}
        >
          ${fmtPrice(active.pt.close)} · {hoverTime}
        </div>
      )}
    </div>
  );
}
