import {
  CandlestickSeries,
  ColorType,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import { useI18n } from "../i18n";
import type { CandlePoint, OverlayLine, OverlayPriceLine } from "../types";

export interface ChartMarkerInput {
  time: number;
  position: "belowBar" | "aboveBar";
  color: string;
  shape: "arrowUp" | "arrowDown";
  text: string;
}

interface CandleChartProps {
  candles: CandlePoint[];
  lines?: OverlayLine[];
  priceLines?: OverlayPriceLine[];
  markers?: ChartMarkerInput[];
  height?: number;
}

export function CandleChart({
  candles,
  lines = [],
  priceLines = [],
  markers = [],
  height = 360,
}: CandleChartProps) {
  const { t } = useI18n();
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || candles.length === 0) return;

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
        timeVisible: true,
      },
      crosshair: {
        vertLine: { color: "#a1a1a1", width: 1, style: LineStyle.Dashed },
        horzLine: { color: "#a1a1a1", width: 1, style: LineStyle.Dashed },
      },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: "#137a4b",
      downColor: "#c50000",
      borderUpColor: "#137a4b",
      borderDownColor: "#c50000",
      wickUpColor: "#137a4b",
      wickDownColor: "#c50000",
    });

    const sortedCandles = [...candles].sort((a, b) => a.time - b.time);
    candleSeries.setData(
      sortedCandles.map((c) => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      })),
    );

    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });
    volumeSeries.setData(
      sortedCandles.map((c) => ({
        time: c.time as UTCTimestamp,
        value: c.quote_volume,
        color: c.close >= c.open ? "#137a4b33" : "#c5000033",
      })),
    );

    for (const line of lines) {
      if (line.data.length === 0) continue;
      const lineSeries = chart.addSeries(LineSeries, {
        color: line.color,
        lineWidth: 2,
        title: line.name,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      const deduped = [...line.data].sort((a, b) => a.time - b.time);
      lineSeries.setData(
        deduped.map((pt) => ({
          time: pt.time as UTCTimestamp,
          value: pt.value,
        })),
      );
    }

    for (const pl of priceLines) {
      if (!Number.isFinite(pl.price)) continue;
      candleSeries.createPriceLine({
        price: pl.price,
        color: pl.color,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: pl.label,
      });
    }

    if (markers.length > 0 && sortedCandles.length > 0) {
      const minTime = sortedCandles[0].time;
      const maxTime = sortedCandles[sortedCandles.length - 1].time;
      const visibleMarkers: SeriesMarker<Time>[] = markers
        .filter((m) => m.time >= minTime && m.time <= maxTime)
        .sort((a, b) => a.time - b.time)
        .map((m) => ({
          time: m.time as UTCTimestamp,
          position: m.position,
          color: m.color,
          shape: m.shape,
          text: m.text,
        }));
      if (visibleMarkers.length > 0) {
        createSeriesMarkers(candleSeries, visibleMarkers);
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
  }, [candles, lines, priceLines, markers, height]);

  if (candles.length === 0) {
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
        {t("暂无 K 线数据（离线模式仅读取本地缓存）", "No candlestick data available (offline mode reads local cache only)")}
      </div>
    );
  }

  return <div ref={containerRef} style={{ width: "100%", height }} />;
}
