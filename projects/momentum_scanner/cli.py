"""Unified CLI entrypoint for momentum_scanner subcommands."""

from __future__ import annotations

import sys

from projects.momentum_scanner import backtest, harvest_history, label_candidates, main as scan_main, qq_brief

COMMANDS = {
    "scan": scan_main.main,
    "backtest": backtest.main,
    "harvest": harvest_history.main,
    "label": label_candidates.main,
    "brief": qq_brief.main,
}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print("Usage: python -m projects.momentum_scanner.cli <scan|backtest|harvest|label|brief> [args...]")
        return 0
    cmd, rest = args[0], args[1:]
    handler = COMMANDS.get(cmd)
    if handler is None:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        return 2
    return handler(rest)


if __name__ == "__main__":
    raise SystemExit(main())
