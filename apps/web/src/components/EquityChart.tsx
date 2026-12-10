import {
  AreaSeries,
  ColorType,
  LineSeries,
  LineStyle,
  createChart,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import { useI18n } from "../i18n";

export interface EquitySeriesInput {
  name: string;
  color: string;
  data: { time: number; value: number }[];
  area?: boolean;
}

interface EquityChartProps {
  series: EquitySeriesInput[];
  height?: number;
}

export function EquityChart({ series, height = 320 }: EquityChartProps) {
  const { t } = useI18n();
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || series.length === 0 || series.every((s) => s.data.length === 0)) return;

    const chart = createChart(el, {
      width: el.clientWidth,
      height,
      layout: {
        background: { type: ColorType.Solid, color: "#ffffff" },
        textColor: "#4d4d4d",
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#f3f3f3" },
        horzLines: { color: "#f3f3f3" },
      },
      rightPriceScale: {
        borderColor: "#ebebeb",
      },
      timeScale: {
        borderColor: "#ebebeb",
        timeVisible: false,
      },
      crosshair: {
        vertLine: { color: "#a1a1a1", width: 1, style: LineStyle.Dashed },
        horzLine: { color: "#a1a1a1", width: 1, style: LineStyle.Dashed },
      },
    });

    for (const s of series) {
      if (s.data.length === 0) continue;
      const ordered = [...s.data].sort((a, b) => a.time - b.time);
      if (s.area) {
        const area = chart.addSeries(AreaSeries, {
          lineColor: s.color,
          topColor: `${s.color}28`,
          bottomColor: `${s.color}02`,
          lineWidth: 2,
          title: s.name,
        });
        area.setData(ordered.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
      } else {
        const line = chart.addSeries(LineSeries, {
          color: s.color,
          lineWidth: 2,
          title: s.name,
          lineStyle: LineStyle.Dashed,
        });
        line.setData(ordered.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
      }
    }

    chart.timeScale().fitContent();

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          chart.applyOptions({ width: entry.contentRect.width });
        }
      }
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [series, height]);

  if (series.length === 0 || series.every((s) => s.data.length === 0)) {
    return (
      <div
        style={{
          height,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          color: "var(--mute)",
          border: "1px dashed var(--line-strong)",
          borderRadius: 6,
          fontSize: 13,
        }}
      >
        {t("暂无净值曲线数据", "No equity curve data available")}
      </div>
    );
  }

  return <div ref={containerRef} style={{ width: "100%", height }} />;
}
