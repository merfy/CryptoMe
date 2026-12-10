"""展示层格式化。

CLI 和 Streamlit 看板共用，保证两边对同一个数字的显示方式一致。
"""

from __future__ import annotations

from datetime import datetime, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PLACEHOLDER = "-"


def resolve_tz(tz: tzinfo | str | None) -> tzinfo | None:
    """把浏览器报上来的时区名（``Asia/Shanghai``）变成 ``tzinfo``。

    认不出来就返回 ``None`` ——那等于「用运行这台机器的本地时区」，也就是第 21 节的老
    行为。时区名认不认识不是页面该关心的事，**不能**因此抛异常把整页带下去。
    已经是 ``tzinfo`` 的原样返回，方便测试直接塞一个固定时区进来。
    """
    if tz is None or isinstance(tz, tzinfo):
        return tz
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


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


def format_duration(seconds: float | None) -> str:
    """扫描用时。取整到秒，超过一分钟写成 `1 分 23 秒`。

    认不出来（`None`）就返回占位符：2026-10-11 之前的快照没记这个字段，编一个数出来
    比空着更糟。界面上的「用时 -」就是「这批老数据没记」的意思。
    """
    if seconds is None or seconds < 0:
        return PLACEHOLDER
    total = int(round(seconds))
    if total < 60:
        return f"{total} 秒"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} 分 {secs} 秒"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} 时 {minutes} 分"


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


def format_rvol(value: float | None) -> str:
    return PLACEHOLDER if value is None else f"{value:.2f}x"


def format_quantity(value: float | None) -> str:
    """下单数量。现货数量可以很小，所以给足有效位，别显示成 0。"""
    if value is None or value <= 0:
        return PLACEHOLDER
    return f"{value:,.6g}"


def format_share(value: float | None) -> str:
    return PLACEHOLDER if value is None else f"{value:.1%}"


def _parse_utc(iso_text: str | None) -> datetime | None:
    """ISO8601 → 带时区的 datetime。没有时区的按 UTC 处理，解析不了返回 None。"""
    if not iso_text:
        return None
    try:
        parsed = datetime.fromisoformat(iso_text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def format_utc(iso_text: str | None, with_date: bool = True) -> str:
    """把 ISO8601 转成界面上的紧凑写法（UTC）。"""
    parsed = _parse_utc(iso_text)
    if parsed is None:
        return iso_text or PLACEHOLDER
    parsed = parsed.astimezone(timezone.utc)
    return parsed.strftime("%m-%d %H:%M:%S" if with_date else "%H:%M:%S")


def format_local(
    iso_text: str | None,
    *,
    tz: tzinfo | str | None = None,
    with_date: bool = True,
) -> str:
    """把 ISO8601（UTC）转成**浏览器所在时区**的紧凑写法，不印时区。

    ``tz`` 由看板用 ``st.context.timezone`` 从浏览器问来（第 27 节）。拿不到时
    （AppTest、CLI、或者浏览器没报）退回**运行这台机器的本地时区**——看板和服务通常
    就在同一台机器上，这是第 21 节的老行为，也是远程部署之前唯一能有的近似。

    界面上不再印 ``CST`` / ``UTC+08:00`` 这类后缀：一屏里到处是时区缩写比没有更吵，
    而本地时间对看板用户就是他自己的时间。要 UTC 的地方（回测、``--end-time``、
    快照文件名）本来走的就是 ``format_utc``。
    """
    parsed = _parse_utc(iso_text)
    if parsed is None:
        return iso_text or PLACEHOLDER
    zone = resolve_tz(tz)
    local = parsed.astimezone(zone) if zone is not None else parsed.astimezone()
    return local.strftime("%m-%d %H:%M:%S" if with_date else "%H:%M:%S")

