"""Pre-registered validation suite for Funding Carry."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from crypto_core.portfolio import split_chronological_folds
from projects.funding_carry import config
from projects.funding_carry.service import run_backtest


def run_validation(
    *,
    funding_dir: Path | None = None,
    save: bool = True,
    report_path: Path | None = None,
) -> dict[str, Any]:
    bt = run_backtest(funding_dir=funding_dir)
    metrics = bt["metrics"]
    bench = bt["benchmark_metrics"]
    raw_curve = bt["raw_curve"]
    folds = split_chronological_folds(raw_curve, n_folds=config.VALIDATION_FOLDS)
    pos_folds = sum(1 for f in folds if f["return_pct"] > 0)

    beats_bench = (
        metrics["sharpe"] > bench["sharpe"]
        or (
            metrics["max_drawdown_pct"] < bench["max_drawdown_pct"]
            and metrics["calmar"] > bench["calmar"]
        )
    )

    gates = [
        {
            "name": f"全样本净 CAGR ≥ {config.GATE_MIN_CAGR_PCT:.1f}%",
            "passed": metrics["cagr_pct"] >= config.GATE_MIN_CAGR_PCT,
            "detail": f"CAGR {metrics['cagr_pct']:+.2f}%",
        },
        {
            "name": f"全样本净 Sharpe ≥ {config.GATE_MIN_SHARPE:.2f}",
            "passed": metrics["sharpe"] >= config.GATE_MIN_SHARPE,
            "detail": f"Sharpe {metrics['sharpe']:.3f}",
        },
        {
            "name": f"最大回撤 ≤ {config.GATE_MAX_DRAWDOWN_PCT:.1f}%",
            "passed": metrics["max_drawdown_pct"] <= config.GATE_MAX_DRAWDOWN_PCT,
            "detail": f"DD {metrics['max_drawdown_pct']:.2f}%",
        },
        {
            "name": f"至少 {config.GATE_MIN_POSITIVE_FOLDS}/{config.VALIDATION_FOLDS} 折为正",
            "passed": pos_folds >= config.GATE_MIN_POSITIVE_FOLDS,
            "detail": f"{pos_folds}/{len(folds)} 折为正",
        },
        {
            "name": "优于无条件全池等权 Carry 基准",
            "passed": beats_bench,
            "detail": f"策略 Sharpe {metrics['sharpe']:.3f} / DD {metrics['max_drawdown_pct']:.2f}% vs 基准 {bench['sharpe']:.3f} / DD {bench['max_drawdown_pct']:.2f}%",
        },
    ]

    passed_all = all(g["passed"] for g in gates)
    report = {
        "strategy_id": "funding_carry_v1",
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "passed": passed_all,
        "status": "paper_ready" if passed_all else "research_failed",
        "metrics": metrics,
        "benchmark_metrics": bench,
        "trades_count": bt["trades_count"],
        "avg_positions": bt["avg_positions"],
        "folds": folds,
        "gates": gates,
    }

    if save:
        out_path = report_path or config.VALIDATION_REPORT_PATH
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def load_saved_validation(report_path: Path | None = None) -> dict[str, Any] | None:
    path = report_path or config.VALIDATION_REPORT_PATH
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
