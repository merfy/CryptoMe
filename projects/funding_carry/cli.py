"""CLI entrypoint for Funding Carry."""

from __future__ import annotations

import argparse
import json

from projects.funding_carry import service, validation
from projects.funding_carry.client import FundingClient


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="funding-carry")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("download", help="Download Binance perpetual funding history")
    sub.add_parser("opportunities", help="Show current funding carry opportunities")
    sub.add_parser("backtest", help="Run historical carry simulation")
    sub.add_parser("validate", help="Run pre-registered validation")
    args = parser.parse_args(argv)

    if args.cmd == "download":
        counts = FundingClient().sync_all(verbose=True)
        print(json.dumps(counts, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "opportunities":
        print(json.dumps(service.compute_opportunities(allow_live_premium=False), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "backtest":
        res = service.run_backtest()
        print(json.dumps({"metrics": res["metrics"], "benchmark": res["benchmark_metrics"], "trades": res["trades_count"]}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "validate":
        report = validation.run_validation(save=True)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["passed"] else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
