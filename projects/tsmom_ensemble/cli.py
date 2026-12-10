"""CLI entrypoint for TSMOM Ensemble."""

from __future__ import annotations

import argparse
import json

from projects.tsmom_ensemble import service, validation


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tsmom-ensemble")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("signals", help="Print current target weights")
    sub.add_parser("backtest", help="Run full backtest")
    val_p = sub.add_parser("validate", help="Run pre-registered validation")
    val_p.add_argument("--trials", type=int, default=200)
    args = parser.parse_args(argv)

    if args.cmd == "signals":
        print(json.dumps(service.compute_current_signals(), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "backtest":
        res = service.run_backtest()
        print(json.dumps({"metrics": res["metrics"], "benchmarks": {"btc": res["benchmarks"]["btc_metrics"], "ew": res["benchmarks"]["ew_metrics"]}}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "validate":
        report = validation.run_validation(trials=args.trials, save=True)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["passed"] else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
