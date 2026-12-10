"""展示层格式化：CLI 输出用。

照抄扫描器 `services/formatting.py` 的口径（同一个数字两边显示成一样），但只搬
本模块真的用得到的那几个——时区、耗时这些函数在这里没有调用方，搬过来就是死代码。
"""

from __future__ import annotations

PLACEHOLDER = "-"


def format_pct(value: float | None, digits: int = 2) -> str:
    return PLACEHOLDER if value is None else f"{value:+.{digits}f}%"


def format_pp(value: float | None, digits: int = 2) -> str:
    """相对强度用的百分点。"""
    return PLACEHOLDER if value is None else f"{value:+.{digits}f}pp"


def format_usd(value: float | None) -> str:
    if value is None:
        return PLACEHOLDER
    for unit, scale in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(value) >= scale:
            return f"${value / scale:.1f}{unit}"
    return f"${value:.0f}"


def format_price(value: float | None) -> str:
    """价格跨度可能从 0.0000007 到 80000，按量级选有效位数。"""
    if value is None or value <= 0:
        return PLACEHOLDER
    if value >= 1000:
        return f"{value:,.2f}"
    if value >= 1:
        return f"{value:.4g}"
    if value >= 0.01:
        return f"{value:.5f}"
    return f"{value:.8f}".rstrip("0")


def format_number(value: float | None, digits: int = 2) -> str:
    """R 倍数这类无量纲数字。"""
    return PLACEHOLDER if value is None else f"{value:+.{digits}f}"


def format_date(open_time_ms: int) -> str:
    from datetime import date

    return date.fromtimestamp(open_time_ms / 1000).isoformat()
