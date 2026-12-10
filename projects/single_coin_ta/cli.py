"""Unified CLI entrypoint for single_coin_ta subcommands."""

from __future__ import annotations

import sys

from projects.single_coin_ta import main as ta_main, price_action

COMMANDS = {
    "ta": ta_main.main,
    "price-action": price_action.main,
}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print("Usage: python -m projects.single_coin_ta.cli <ta|price-action> [args...]")
        return 0
    cmd, rest = args[0], args[1:]
    handler = COMMANDS.get(cmd)
    if handler is None:
        return ta_main.main(args)
    return handler(rest)


if __name__ == "__main__":
    raise SystemExit(main())
