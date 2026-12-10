import { Lock, LogIn, OctagonAlert, RefreshCw, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { TermTip } from "../components/TermTip";
import { useI18n } from "../i18n";
import type { AuthUser, EquityPoint, PaperAccountSummary, PaperTrade } from "../types";
import { fmtPrice, fmtUsd } from "../utils/format";

interface PaperTradingPageProps {
  summary: PaperAccountSummary | null;
  onRefresh: () => Promise<void>;
  user?: AuthUser | null;
  publicMode?: boolean;
  onOpenAuth?: () => void;
}

export function PaperTradingPage({
  summary,
  onRefresh,
  user = null,
  publicMode = false,
  onOpenAuth,
}: PaperTradingPageProps) {
  const { t, fmtTime } = useI18n();
  const [trades, setTrades] = useState<PaperTrade[]>([]);
  const [equity, setEquity] = useState<EquityPoint[]>([]);
  const [orderSymbol, setOrderSymbol] = useState("BTCUSDT");
  const [orderNotional, setOrderNotional] = useState("500");
  const [orderStop, setOrderStop] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function loadDetails() {
    if (publicMode && !user) return;
    try {
      const [tr, eq] = await Promise.all([api.getPaperTrades(100), api.getPaperEquity(100)]);
      setTrades(tr.items);
      setEquity(eq.items);
    } catch {
      setTrades([]);
      setEquity([]);
    }
  }

  useEffect(() => {
    void loadDetails();
  }, [summary?.equity_usd, summary?.open_positions_count, user?.id, publicMode]);

  const isGuestPublic = publicMode && !user;

  async function handleMtm() {
    if (isGuestPublic) {
      onOpenAuth?.();
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const res = await api.markToMarket(true);
      await onRefresh();
      await loadDetails();
      setNotice(
        res.closed_trades.length > 0
          ? `盯市完成，触发止损平仓 ${res.closed_trades.length} 笔`
          : "已完成最新市价估值",
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleStop() {
    if (isGuestPublic) {
      onOpenAuth?.();
      return;
    }
    if (!summary) return;
    await api.togglePaperStop(!summary.stopped);
    await onRefresh();
  }

  async function handleClose(positionId: number) {
    if (isGuestPublic) {
      onOpenAuth?.();
      return;
    }
    setBusy(true);
    try {
      await api.closePaperPosition(positionId);
      await onRefresh();
      await loadDetails();
    } finally {
      setBusy(false);
    }
  }

  async function handleManualOrder(e: React.FormEvent) {
    e.preventDefault();
    if (isGuestPublic) {
      onOpenAuth?.();
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const res = await api.submitPaperOrder({
        symbol: orderSymbol.trim().toUpperCase(),
        notional_usd: Number(orderNotional),
        stop_price: orderStop ? Number(orderStop) : null,
        source_project: "manual",
        strategy_id: "manual",
        notes: "Workbench manual paper order",
      });
      setNotice(res.message);
      await onRefresh();
      await loadDetails();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleReset() {
    if (isGuestPublic) {
      onOpenAuth?.();
      return;
    }
    if (!window.confirm("确认重置模拟盘账户资金和持仓记录？")) return;
    await api.resetPaperAccount();
    await onRefresh();
    await loadDetails();
    setNotice("模拟盘账户已重置");
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="page-eyebrow">EXECUTION · PAPER & GUARDRAILS</div>
          <h1 className="page-title">{t("模拟盘 & 风控执行台", "Paper Trading & Guardrails")}</h1>
          <p className="page-desc">
            {t(
              "本地 SQLite 模拟账本（含双边 0.1% 手续费 + 0.05% 滑点）与硬风控熔断器。",
              "Isolated paper ledger (0.1% round-trip fee + 0.05% slippage) with hard risk circuit breakers.",
            )}
          </p>
        </div>

        <div className="actions-row">
          <button className="btn" onClick={handleMtm} disabled={busy}>
            <RefreshCw size={14} />
            {t("市价估值 & 止损检查", "Mark-to-Market & Stops")}
          </button>
          <button
            className={summary?.stopped ? "btn btn-primary" : "btn btn-danger"}
            onClick={handleToggleStop}
          >
            <OctagonAlert size={14} />
            {summary?.stopped ? t("解除 STOP 熔断", "Release STOP") : t("激活紧急 STOP", "Trigger Emergency STOP")}
          </button>
          <button className="btn" onClick={handleReset}>
            <RotateCcw size={14} />
            {t("重置账户", "Reset Account")}
          </button>
        </div>
      </div>

      {isGuestPublic && (
        <div className="banner banner-info">
          <span>
            {t(
              "当前为模拟盘功能预览（注册非强制）。登录后即可解锁您的独立 $10,000 模拟账本、下单与云端持仓保存。",
              "Guest paper preview (sign-up optional). Sign in to unlock your isolated $10,000 paper ledger and trade history.",
            )}
          </span>
          {onOpenAuth && (
            <button className="btn btn-sm btn-primary" onClick={onOpenAuth}>
              <LogIn size={13} />
              {t("登录 / 注册", "Sign In / Up")}
            </button>
          )}
        </div>
      )}

      {summary?.stopped && (
        <div className="banner banner-danger">
          <strong>{t("紧急 STOP 文件已激活：", "Emergency STOP Active: ")}</strong>{" "}
          {t("所有新开仓指令将被风控模块拦截，直到手动解除。", "All new opening orders are blocked by risk guardrails until manually cleared.")}
        </div>
      )}
      {notice && <div className="banner banner-info">{notice}</div>}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">
            <TermTip termId="sharpe_calmar">{t("模拟总净值", "PAPER EQUITY")}</TermTip>
          </div>
          <div className="kpi-value">{fmtUsd(summary?.equity_usd)}</div>
          <div className="kpi-sub">{t("初始", "Initial")} {fmtUsd(summary?.initial_equity_usd)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">{t("可用现金", "AVAILABLE CASH")}</div>
          <div className="kpi-value">{fmtUsd(summary?.cash_usd)}</div>
          <div className="kpi-sub">{t("持仓", "Open")} {summary?.open_positions_count ?? 0}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">{t("已实现盈亏 / 浮盈", "REALIZED / UNREALIZED")}</div>
          <div
            className={`kpi-value ${
              (summary?.realized_pnl_usd ?? 0) >= 0 ? "text-pos" : "text-neg"
            }`}
          >
            {fmtUsd(summary?.realized_pnl_usd)}
          </div>
          <div className="kpi-sub">{t("浮动", "uPnL")} {fmtUsd(summary?.unrealized_pnl_usd)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">{t("实盘通道状态", "LIVE CHANNEL")}</div>
          <div className="kpi-value" style={{ fontSize: 15, display: "flex", alignItems: "center", gap: 6 }}>
            <Lock size={15} />
            {summary?.live_unlocked ? t("已解锁", "Unlocked") : t("默认锁定", "Locked by Default")}
          </div>
          <div className="kpi-sub">
            {t("上限", "Max")} {summary?.guardrails.max_positions} {t("仓", "pos")} · {t("单笔 ≤", "Per trade ≤")} {summary?.guardrails.max_position_pct}% · {t("日亏熔断", "Daily stop")} {summary?.guardrails.max_daily_loss_pct}%
          </div>
        </div>
      </div>

      <div className="split-grid" style={{ marginBottom: 16 }}>
        <div className="card">
          <div className="section-title">{t("当前持仓", "Open Positions")} ({summary?.positions.length ?? 0})</div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("币种", "Coin")}</th>
                  <th>{t("入场价", "Entry")}</th>
                  <th>{t("现价", "Price")}</th>
                  <th><TermTip termId="r_multiple_corr">{t("止损价", "Stop")}</TermTip></th>
                  <th>{t("浮盈", "uPnL")}</th>
                  <th>{t("来源", "Source")}</th>
                  <th>{t("操作", "Action")}</th>
                </tr>
              </thead>
              <tbody>
                {(summary?.positions ?? []).map((p) => (
                  <tr key={p.id}>
                    <td className="mono">{p.symbol}</td>
                    <td className="num">{fmtPrice(p.entry_price)}</td>
                    <td className="num">{fmtPrice(p.current_price)}</td>
                    <td className="num">{fmtPrice(p.stop_price)}</td>
                    <td className={`num ${p.unrealized_pnl_usd >= 0 ? "text-pos" : "text-neg"}`}>
                      {fmtUsd(p.unrealized_pnl_usd)}
                    </td>
                    <td style={{ fontSize: 12, color: "var(--mute)" }}>{p.source_project}</td>
                    <td>
                      <button className="btn btn-sm" onClick={() => handleClose(p.id)}>
                        {t("平仓", "Close")}
                      </button>
                    </td>
                  </tr>
                ))}
                {(summary?.positions.length ?? 0) === 0 && (
                  <tr>
                    <td colSpan={7} style={{ textAlign: "center", color: "var(--mute)", padding: 24 }}>
                      {t(
                        "当前空仓，可从强势币动量扫描一键发送或右侧手动模拟下单",
                        "No open positions; send a plan from Momentum Scan or submit a manual order on the right.",
                      )}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <div className="section-title">{t("手动模拟下单（受风控护栏约束）", "Manual Paper Order (Guardrailed)")}</div>
          <form onSubmit={handleManualOrder} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div className="actions-row">
              <input
                className="input mono"
                style={{ width: 130 }}
                value={orderSymbol}
                onChange={(e) => setOrderSymbol(e.target.value)}
                placeholder="BTCUSDT"
              />
              <input
                className="input mono"
                style={{ width: 120 }}
                type="number"
                value={orderNotional}
                onChange={(e) => setOrderNotional(e.target.value)}
                placeholder={t("金额 USDT", "Notional USDT")}
              />
              <input
                className="input mono"
                style={{ width: 120 }}
                type="number"
                step="any"
                value={orderStop}
                onChange={(e) => setOrderStop(e.target.value)}
                placeholder={t("止损价 (可选)", "Stop (Optional)")}
              />
              <button className="btn btn-primary" type="submit" disabled={busy}>
                {t("模拟买入", "Paper Buy")}
              </button>
            </div>
            <div style={{ fontSize: 12, color: "var(--mute)" }}>
              {t(
                `默认最大单笔仓位为净值的 ${summary?.guardrails.max_position_pct ?? 10}%（约 ${fmtUsd(((summary?.equity_usd ?? 10000) * (summary?.guardrails.max_position_pct ?? 10)) / 100)}），超过会被风控护栏自动拦截。`,
                `Default max single position is ${summary?.guardrails.max_position_pct ?? 10}% of equity (~${fmtUsd(((summary?.equity_usd ?? 10000) * (summary?.guardrails.max_position_pct ?? 10)) / 100)}); larger orders are rejected by guardrails.`,
              )}
            </div>
          </form>

          <div style={{ marginTop: 18 }}>
            <div className="section-title">{t("净值快照记录", "Equity Snapshots")} ({equity.length})</div>
            <div className="table-wrap" style={{ maxHeight: 160, overflowY: "auto" }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{t("时间", "Time")}</th>
                    <th>{t("净值", "Equity")}</th>
                    <th>{t("现金", "Cash")}</th>
                    <th>{t("浮盈", "uPnL")}</th>
                  </tr>
                </thead>
                <tbody>
                  {[...equity].reverse().slice(0, 15).map((pt, i) => (
                    <tr key={`${pt.timestamp}-${i}`}>
                      <td className="mono" style={{ fontSize: 12 }}>{fmtTime(pt.timestamp)}</td>
                      <td className="num">{fmtUsd(pt.equity_usd)}</td>
                      <td className="num">{fmtUsd(pt.cash_usd)}</td>
                      <td className="num">{fmtUsd(pt.unrealized_pnl_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="section-title">{t("历史成交账本", "Closed Trade Ledger")} ({trades.length})</div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("平仓时间", "Closed At")}</th>
                <th>{t("币种", "Coin")}</th>
                <th>{t("入场", "Entry")}</th>
                <th>{t("出场", "Exit")}</th>
                <th>{t("净盈亏", "Net PnL")}</th>
                <th>{t("手续费", "Fee")}</th>
                <th><TermTip termId="r_multiple_corr">{t("R倍数", "R-Mult")}</TermTip></th>
                <th>{t("来源", "Source")}</th>
                <th>{t("原因", "Reason")}</th>
              </tr>
            </thead>
            <tbody>
              {trades.map((tr) => (
                <tr key={tr.id}>
                  <td className="mono" style={{ fontSize: 12 }}>{fmtTime(tr.closed_at)}</td>
                  <td className="mono">{tr.symbol}</td>
                  <td className="num">{fmtPrice(tr.entry_price)}</td>
                  <td className="num">{fmtPrice(tr.exit_price)}</td>
                  <td className={`num ${tr.realized_pnl_usd >= 0 ? "text-pos" : "text-neg"}`}>
                    {fmtUsd(tr.realized_pnl_usd)}
                  </td>
                  <td className="num">{fmtUsd(tr.fee_usd)}</td>
                  <td className="num">
                    {tr.r_multiple !== null ? `${tr.r_multiple >= 0 ? "+" : ""}${tr.r_multiple.toFixed(2)}R` : "-"}
                  </td>
                  <td style={{ fontSize: 12, color: "var(--mute)" }}>{tr.source_project}</td>
                  <td style={{ fontSize: 12, color: "var(--mute)" }}>{tr.close_reason}</td>
                </tr>
              ))}
              {trades.length === 0 && (
                <tr>
                  <td colSpan={9} style={{ textAlign: "center", color: "var(--mute)", padding: 24 }}>
                    {t("暂无已平仓交易记录", "No closed paper trades yet")}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
