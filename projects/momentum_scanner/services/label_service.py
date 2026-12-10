"""用 TypeSafe Jev 给候选打语义标签（docs 36）。纯函数，不碰网络、不读文件。

要解决的问题：扫描器挑出来的候选**已经涨了一大截**，光看「+41%」这个数字分不出
两种完全不同的东西——「沿着均线爬了三天、每次回踩都被买走」，和「最近 4 小时
垂直拉起来、现在正贴着最高价」。前者是趋势，后者常常是派发。数字口径的东西
（涨幅、RVOL、资金费率）扫描器已经全有了，所以这里补的是**形态语义**。

做法分两半，边界很硬：

* 代码算：把扫描时刻之前的 1h K 线压成一组确定性的形态指标（回踩深度、涨幅有
  多少集中在最后几小时、量能分布……）。这部分是可复现的算术，不进模型。
* Jev 算：只回答「这看起来像不像垂直拉升的尾部」这类**语义**判断，输出概率。

标签本身**不是胜率**。Jev 回答「接下来会涨吗」实测只有 0.49，问涨跌等于抛硬币；
所以胜率必须由 ``label_backtest`` 拿我们自己语料里的实际后续收益分组去算。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
from typing import Any, Sequence

from projects.momentum_scanner.clients.binance import Candle
from projects.momentum_scanner.services.scan_service import Candidate

# 形态指标的输入窗口。少于这个根数算出来的形状不可信，直接不打标签。
MIN_LOOKBACK_HOURS = 24

SHAPE_OPTIONS = (
    "vertical_blowoff",
    "orderly_trend",
    "base_breakout",
    "choppy_junk",
)

# 落盘 / 统计时按这个顺序遍历标签：(落盘字段名, 问题 id, kind)。
# 字段名带 ``p_`` 前缀是为了在报告里一眼看出「这是概率，不是胜率」——两者混在
# 一张表里最容易读错（见模块开头）。问题 id 必须单独列出来，不能靠字段名去猜。
LABEL_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("p_exhaustion", "exhaustion", "noul"),
    ("p_orderly", "orderly", "noul"),
    ("p_hype", "hype", "noul"),
    ("p_dip_support", "dip_support", "noul"),
    *((f"shape_{option}", "shape", "choice") for option in SHAPE_OPTIONS),
)


def _pct(numerator: float, denominator: float) -> float:
    if not denominator:
        return 0.0
    return (numerator / denominator - 1.0) * 100.0


def microstructure(candles: Sequence[Candle]) -> dict[str, Any] | None:
    """把 T0 之前的 1h K 线压成一组形态指标；根数不够返回 ``None``。

    全部只用扫描时刻**之前**的数据，没有前视。
    """
    if len(candles) < MIN_LOOKBACK_HOURS:
        return None

    closes = [candle.close for candle in candles]
    highs = [candle.high for candle in candles]
    lows = [candle.low for candle in candles]
    volumes = [candle.quote_volume for candle in candles]
    last = closes[-1]
    first = closes[0]

    # 最低点出现在窗口的哪个位置：越靠前说明「启动得早」，靠后说明刚起跳。
    low_index = min(range(len(lows)), key=lambda i: lows[i])
    high_index = max(range(len(highs)), key=lambda i: highs[i])

    # 从**之前**形成的高点回撤的最大深度（不是当前位置）：一路直上的票这个值接近 0，
    # 有台阶、有回踩的票这个值明显更深。
    #
    # 高点必须先于这根 K 线：拿同一根的高点比自己的低点，会把「开盘就往上冲到收盘」
    # 的那一根算成一次巨大回撤（实测一根 1.0→1.30 的阳线会被算成 -23%）。
    running_high = highs[0]
    max_retrace = 0.0
    for i in range(1, len(lows)):
        if running_high > 0:
            max_retrace = min(max_retrace, (lows[i] / running_high - 1.0) * 100.0)
        running_high = max(running_high, highs[i])

    tail = candles[-6:]
    wick, full_range = 0.0, 0.0
    for candle in tail:
        full_range += max(candle.high - candle.low, 0.0)
        wick += max(candle.high - max(candle.open, candle.close), 0.0)

    recent_volume = sum(volumes[-4:])
    hour_volume = median(volumes) or 0.0
    window_move = last - first
    last4_move = last - closes[-5] if len(closes) >= 5 else 0.0
    up_hours = sum(
        1 for candle in candles[-12:] if candle.close > candle.open
    ) if len(candles) >= 12 else 0

    return {
        "hours_in_window": len(candles),
        "change_since_window_start_pct": round(_pct(last, first), 2),
        "change_last_6h_pct": round(_pct(last, closes[-7]), 2) if len(closes) >= 7 else None,
        "run_up_from_window_low_pct": round(_pct(last, lows[low_index]), 2),
        "hours_since_window_low": len(candles) - 1 - low_index,
        "hours_since_window_high": len(candles) - 1 - high_index,
        "retained_from_window_high_pct": round(_pct(last, highs[high_index]), 2),
        "max_retrace_from_running_high_pct": round(max_retrace, 2),
        # 整段涨幅有多少集中在最后 4 小时：接近 1 就是「尾段垂直」，接近 0 就是
        # 「很早就涨完了、现在在横着走」。
        "last_4h_share_of_window_move": (
            round(last4_move / window_move, 3) if abs(window_move) > 1e-12 else None
        ),
        "up_hours_of_last_12": up_hours,
        "last_4h_volume_vs_median_hour": (
            round(recent_volume / (hour_volume * 4), 2) if hour_volume else None
        ),
        "upper_wick_share_of_last_6h": (
            round(wick / full_range, 3) if full_range else None
        ),
        # 逐小时收盘相对「T-24h」的涨跌，让模型能看出形状本身，而不只是几个比值。
        "hourly_close_pct_from_t_minus_24h": _tail_closes(closes),
        "hourly_volume_vs_window_median": _tail_volumes(volumes, hour_volume),
    }


def _tail_closes(closes: Sequence[float]) -> list[float]:
    window = closes[-25:]
    base = window[0]
    if not base:
        return []
    return [round((value / base - 1.0) * 100.0, 1) for value in window]


def _tail_volumes(volumes: Sequence[float], baseline: float) -> list[float]:
    if not baseline:
        return []
    return [round(value / baseline, 2) for value in volumes[-24:]]


def market_cap_band(market_cap_usd: float | None) -> str | None:
    """市值分档。给模型一个「这是大盘还是微盘」的粗刻度——它看到 3e8 未必有感觉。"""
    if not market_cap_usd or market_cap_usd <= 0:
        return None
    if market_cap_usd >= 10_000_000_000:
        return "large_cap"
    if market_cap_usd >= 1_000_000_000:
        return "mid_cap"
    if market_cap_usd >= 100_000_000:
        return "small_cap"
    return "micro_cap"


def build_state(
    candidate: Candidate, features: dict[str, Any], *, btc_change_24h_pct: float | None = None
) -> dict[str, Any]:
    """拼出交给 Jev 的状态。缺的字段整条略去，并在 notes 里说明。"""
    asset: dict[str, Any] = {"symbol": candidate.symbol, "name": candidate.name}
    band = market_cap_band(candidate.market_cap_usd)
    if band:
        asset["market_cap_band"] = band
        asset["market_cap_usd"] = round(candidate.market_cap_usd)
    if candidate.quote_volume_24h_usd:
        asset["spot_quote_volume_24h_usd"] = round(candidate.quote_volume_24h_usd)

    move: dict[str, Any] = {
        "change_24h_pct": candidate.change_24h_pct,
        "rvol50": candidate.rvol50,
    }
    if candidate.rel_strength_pp is not None:
        move["relative_strength_vs_btc_pp"] = candidate.rel_strength_pp
    btc = candidate.btc_change_24h_pct if candidate.btc_change_24h_pct is not None else btc_change_24h_pct
    if btc is not None:
        move["btc_change_24h_pct"] = btc

    derivatives: dict[str, Any] = {}
    if candidate.oi_change_24h_pct is not None:
        derivatives["oi_change_24h_pct"] = candidate.oi_change_24h_pct
    if candidate.funding_8h_pct is not None:
        derivatives["funding_8h_pct"] = candidate.funding_8h_pct

    state: dict[str, Any] = {
        "asset": asset,
        "scan_time_readings_at_t0": move,
        "price_shape_before_t0": features,
        "scanner_flags_at_t0": {
            "score": candidate.score_text,
            "veto_codes": list(candidate.veto_codes),
            "distribution_signals": list(candidate.distribution_signals),
        },
        "notes": [
            "所有数值都是扫描时刻 T0 的读数以及 T0 之前的 1h K 线，不含 T0 之后的任何信息。",
            "hourly_close_pct_from_t_minus_24h 是最近 25 个小时的收盘价相对 T0-24h 的涨跌百分比。",
            "hourly_volume_vs_window_median 是逐小时成交额相对窗口内中位数的小时倍数。",
            "缺的字段表示这次快照没有该数据，不是 0。",
        ],
    }
    if derivatives:
        state["derivatives_at_t0"] = derivatives
    return state


QUESTIONS: dict[str, Any] = {
    "exhaustion": {
        "type": "noul",
        "instructions": (
            "看 `price_shape_before_t0` 里的走势形状：这波上涨像不像**末端垂直拉升**"
            "（最后一两段几乎垂直、涨幅高度集中在最后几小时、价格正贴着区间最高价、"
            "前面完全没有像样的回踩），而不是一路有台阶的推进？"
        ),
        "criteria": {
            "true": "尾段近乎垂直、涨幅集中在末端、价格贴着最高价、回踩极浅",
            "false": "上涨分布在更长时间里，过程中有可见的回踩或横盘",
        },
    },
    "orderly": {
        "type": "noul",
        "instructions": (
            "这波上涨像不像**有秩序的趋势**：推进比较稳、回踩浅但确实存在、"
            "回踩之后继续走高（higher lows），而不是一根线拉上去或者来回乱蹦？"
        ),
        "criteria": {
            "true": "有台阶、有回踩、逐级抬高",
            "false": "要么一根线直上，要么上下乱蹦没有结构",
        },
    },
    "hype": {
        "type": "noul",
        "instructions": (
            "结合 `asset`（符号、名称、市值档）和走势，这更像**低质量的炒作拉升**"
            "（微盘/迷因属性、缺乏可见的基本面催化、成交以脉冲为主），"
            "还是像**有真实催化的资产在被重新定价**？"
        ),
        "criteria": {
            "true": "微盘迷因属性明显、像纯情绪炒作",
            "false": "有基本面或明确叙事支撑，或是流动性充足的主流资产",
        },
    },
    "dip_support": {
        "type": "noul",
        "instructions": (
            "假设 T0 之后价格回踩 3% 到 8%：从走势结构和量能看，这更像是**会被买走的"
            "健康回踩**，还是**整段涨幅开始回吐的起点**？"
        ),
        "criteria": {
            "true": "像健康回踩，回踩位附近有承接",
            "false": "像回吐起点，回踩之后大概率继续往下",
        },
    },
    "shape": {
        "type": "choice",
        "instructions": "用一句话概括：T0 之前这波上涨的最贴切形状是哪一个？",
        "criteria": {
            "vertical_blowoff": "末端近乎垂直的拉升，价格贴在最高价",
            "orderly_trend": "稳步推进、有回踩、逐级抬高",
            "base_breakout": "先长时间横盘/筑底，然后放量突破",
            "choppy_junk": "上下乱蹦，没有可辨认的结构",
        },
    },
}


def parse_answers(payload: dict[str, Any]) -> dict[str, float]:
    """把响应里的 ``answers`` 摊平成一个数值字典。缺的答案整条略去。"""
    answers = payload.get("answers") or {}
    labels: dict[str, float] = {}
    for name, question_id, kind in LABEL_FIELDS:
        if kind == "choice":
            option = name[len("shape_") :]
            probabilities = (answers.get(question_id) or {}).get("probabilities") or {}
            if option in probabilities:
                labels[name] = round(float(probabilities[option]), 3)
            continue
        answer = answers.get(question_id)
        if isinstance(answer, dict) and answer.get("noul") is not None:
            labels[name] = round(float(answer["noul"]), 3)
    return labels


@dataclass(frozen=True)
class LabelRecord:
    """一条标签。一个 (快照, 交易对) 只有一条——重跑时按这个键去重。"""

    snapshot: str
    symbol: str
    tier: str | None
    entry_price: float
    model: str
    labeled_utc: str
    labels: dict[str, float] = field(default_factory=dict)
    usage: dict[str, int] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.snapshot}:{self.symbol}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot": self.snapshot,
            "symbol": self.symbol,
            "tier": self.tier,
            "entry_price": self.entry_price,
            "model": self.model,
            "labeled_utc": self.labeled_utc,
            "labels": dict(self.labels),
            "usage": dict(self.usage),
        }

    @staticmethod
    def from_dict(payload: dict[str, Any]) -> "LabelRecord":
        return LabelRecord(
            snapshot=payload["snapshot"],
            symbol=payload["symbol"],
            tier=payload.get("tier"),
            entry_price=float(payload.get("entry_price") or 0.0),
            model=payload.get("model") or "",
            labeled_utc=payload.get("labeled_utc") or "",
            labels=dict(payload.get("labels") or {}),
            usage=dict(payload.get("usage") or {}),
        )
