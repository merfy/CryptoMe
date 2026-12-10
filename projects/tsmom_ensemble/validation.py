"""Pre-registered validation suite for TSMOM Ensemble."""

from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from crypto_core.paths import MARKET_DATA_DIR
from crypto_core.portfolio import load_daily_panel, split_chronological_folds
from projects.tsmom_ensemble import config
from projects.tsmom_ensemble.service import (
    _benchmark_curves,
    prepare_panel,
    shift_scores_for_permutation,
    simulate_prepared,
)


def run_validation(
    *,
    market_data_dir: Path | None = None,
    trials: int = config.PERMUTATION_TRIALS,
    seed: int = config.VALIDATION_SEED,
    save: bool = True,
    report_path: Path | None = None,
) -> dict[str, Any]:
    panel = load_daily_panel(
        market_data_dir=market_data_dir or MARKET_DATA_DIR,
        min_bars=config.MIN_HISTORY_BARS,
    )
    prep = prepare_panel(panel, start_date=config.DEFAULT_START_DATE, top_n=config.UNIVERSE_TOP_N)
    sim = simulate_prepared(prep, target_vol=config.DEFAULT_TARGET_VOL)
    bench = _benchmark_curves(prep)

    metrics = sim["metrics"]
    folds = split_chronological_folds(sim["equity_curve"], n_folds=config.VALIDATION_FOLDS)
    pos_folds = sum(1 for f in folds if f["return_pct"] > 0)

    rng = random.Random(seed)
    ctrl_sharpes: list[float] = []
    for _ in range(trials):
        shifted = shift_scores_for_permutation(prep, rng)
        ctrl = simulate_prepared(prep, target_vol=config.DEFAULT_TARGET_VOL, score_overrides=shifted)
        ctrl_sharpes.append(ctrl["metrics"]["sharpe"])

    beats_or_equal = sum(1 for s in ctrl_sharpes if s >= metrics["sharpe"])
    p_value = (beats_or_equal + 1) / (trials + 1)
    ew_sharpe = bench["ew_metrics"].get("sharpe", 0.0)

    gates = [
        {
            "name": f"全样本净 Sharpe ≥ {config.GATE_MIN_SHARPE:.2f}",
            "passed": metrics["sharpe"] >= config.GATE_MIN_SHARPE,
            "detail": f"Sharpe {metrics['sharpe']:.3f}",
        },
        {
            "name": f"至少 {config.GATE_MIN_POSITIVE_FOLDS}/{config.VALIDATION_FOLDS} 折为正",
            "passed": pos_folds >= config.GATE_MIN_POSITIVE_FOLDS,
            "detail": f"{pos_folds}/{len(folds)} 折为正",
        },
        {
            "name": f"最大回撤 ≤ {config.GATE_MAX_DRAWDOWN_PCT:.1f}%",
            "passed": metrics["max_drawdown_pct"] <= config.GATE_MAX_DRAWDOWN_PCT,
            "detail": f"DD {metrics['max_drawdown_pct']:.2f}%",
        },
        {
            "name": f"优于 EW 基准且击败 {trials} 次循环随机择时 (p ≤ {config.GATE_MAX_P_VALUE})",
            "passed": metrics["sharpe"] > ew_sharpe and p_value <= config.GATE_MAX_P_VALUE,
            "detail": f"策略 {metrics['sharpe']:.3f} vs EW {ew_sharpe:.3f} · 对照 p={p_value:.3f}",
        },
        {
            "name": "剔除最佳自然年后 CAGR > 0%",
            "passed": metrics["cagr_ex_best_year_pct"] > 0.0,
            "detail": f"CAGR ex-best {metrics['cagr_ex_best_year_pct']:+.2f}%",
        },
    ]

    passed_all = all(g["passed"] for g in gates)
    report = {
        "strategy_id": "tsmom_ensemble_v1",
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "passed": passed_all,
        "status": "paper_ready" if passed_all else "research_failed",
        "metrics": metrics,
        "avg_daily_turnover_pct": sim["avg_daily_turnover_pct"],
        "avg_invested_pct": sim["avg_invested_pct"],
        "benchmarks": {
            "btc": bench["btc_metrics"],
            "ew": bench["ew_metrics"],
        },
        "folds": folds,
        "control": {
            "trials": trials,
            "mean_sharpe": round(sum(ctrl_sharpes) / max(1, len(ctrl_sharpes)), 3),
            "p_value": round(p_value, 4),
        },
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
