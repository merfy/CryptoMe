"""看板的纯逻辑层：筛选、卡片、表格行。

刻意不 import streamlit —— 这样界面逻辑可以离线单测，app.py 只剩渲染。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone, tzinfo
from statistics import median
from typing import Iterable, Sequence

from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services.formatting import (
    PLACEHOLDER,
    format_duration,
    format_quantity,
    format_pct,
    format_price,
    format_pp,
    format_rvol,
    format_usd,
    format_local,
)
from projects.momentum_scanner.services.scan_service import DATA_QUALITY_OK, Candidate, ScanResult
from projects.momentum_scanner.services.veto_service import STATUS_PASSED, STATUS_TRIGGERED, STATUS_UNKNOWN, is_advisory

TIER_ALL = "全部"
TIER_STRONG = "5/5 强势候选"
TIER_WATCH = "4/5 观察候选"
TIER_FILTERS = (TIER_ALL, TIER_STRONG, TIER_WATCH)

# 等级图标：**切换按钮和候选表最左列共用同一套**，所以看着永远是一个东西。
# 不点进去也能看出这只币在哪一档（火＝强势、眼＝观察、空圈＝未入选）。
#
# 和导航项一样用 `:material/...:`：两边都认这套语法——侧边栏是 `st.button(icon=...)`，
# 候选表那格是 `ButtonColumn`（`:material/x:` 画在 canvas 里也是图标，一开始看 DOM 是
# 原样文本、据此误判过一次，截图才看出来）。中间试过彩色圆点 emoji 对齐柱状图配色，
# 用户反馈图标本身改了样，于是**图标以子菜单为准**、放弃颜色（第 38.5 节）。
TIER_ICONS = {
    settings.TIER_STRONG: ":material/local_fire_department:",
    settings.TIER_WATCH: ":material/visibility:",
}
TIER_ICON_FALLBACK = ":material/radio_button_unchecked:"

# 候选表最左边那一列：候选等级图标，同时是「跳到这只币」的按钮（见 app.py 的
# ButtonColumn）。它不算数据列——`candidate_rows` 不产这一列，由 app.py 插进去，
# 所以 CANDIDATE_COLUMNS 里也没有它。
JUMP_COLUMN = "查看"

# 「出现次数」：这只币在**历史语料**里上过几轮榜（第 42 节；第 46 节改成不含当前读数）。
# 数据和 JUMP_COLUMN 一样由 app.py 插进去——`candidate_rows` 只拿得到一轮的候选，
# 数不出来。列名放这里，免得 app.py 和测试各写一遍。位置跟着「等级」走（第 43 节）。
SCAN_COUNT_COLUMN = "出现次数"

# 候选表第一列的交易对（`MAGICUSDT`）。第 44 节起**默认收起**——左边那列图标是跳转入口，
# 右边紧跟着资产代码和项目名称，这一列只是把同一条信息写得长一点。放常量是因为 app.py
# 要拿它去关列、测试要拿它去关/开列。
TRADE_PAIR_COLUMN = "交易对"

# 界面显示用：交易对 → 资产代码。现货扫描目前全是 USDT 计价，后缀列表还是写全一点，
# 万一数据里混进 USDC / FDUSD 报价的也能剥干净。
QUOTE_SUFFIXES = ("USDT", "USDC", "FDUSD", "TUSD", "BUSD")


def display_symbol(symbol: str) -> str:
    """交易对（`LUMIAUSDT`）→ 界面显示的资产代码（`LUMIA`）。

    第 54 节起页面上所有出现币种对的地方只显示资产代码，不带计价币后缀；内部匹配、
    session 键、图表选择器仍用完整交易对。
    """
    for quote in QUOTE_SUFFIXES:
        if symbol.endswith(quote) and len(symbol) > len(quote):
            return symbol[: -len(quote)]
    return symbol


CANDIDATE_COLUMNS = (
    TRADE_PAIR_COLUMN,
    "资产代码",
    "项目名称",
    "等级",
    "当前价格",
    "滚动24h涨幅",
    "RVOL50",
    "流通市值",
    "24h成交额",
    "BTC滚动24h涨幅",
    "相对BTC强度",
    "满足条件数量",
    "数据质量状态",
    "Binance现货核验",
)

# 筛选标签用的短名字：pills 上要塞下数量和点击区，不能照搬 TIER_FILTERS 的长文本。
TIER_CHIP_LABELS = {
    TIER_ALL: "全部",
    TIER_STRONG: "5/5 强势",
    TIER_WATCH: "4/5 观察",
}

# 详情面板里等级徽章的颜色。只表示「哪一档」，不表示好坏，也不是买卖暗示。
TIER_BADGE_COLORS = {
    settings.TIER_STRONG: "green",
    settings.TIER_WATCH: "orange",
}
TIER_BADGE_FALLBACK = "gray"
TIER_UNRANKED = "未入选"

# 图表里等级的固定配色（顺序也就是图例的顺序：强势 → 观察 → 未入选）。
#
# 和徽章那套（TIER_BADGE_COLORS，用 Streamlit 的语义色板跟着主题走）不同，图表要自己给
# 色值，所以这里挑了三个中间调：浅色和深色背景上都读得清。两件事必须一起钉住——
#   1. 用主题自带的分类色板也行，但它是按「数据里出现的先后」发颜色的：这一轮没扫出
#      「观察」，下一轮同一个等级的配色就换了，图例还在、颜色对不上，比没图例更糟；
#   2. 钉住顺序又会让「未入选」拿到最抢眼的那个色（分类色板的第三个通常是红），
#      而这档恰恰是最该退到背景里去的。所以颜色自己选，别交给色板。
# 价格走势里那条连接线。刻意用一个中性灰：颜色在这个图里只用来表示「点属于哪一档」，
# 线再上色的话，分档变过的地方会被 Vega 切成两段，看着像断了（见 _price_chart）。
PRICE_LINE_COLOR = "#64748B"

TIER_CHART_COLORS = {
    settings.TIER_STRONG: "#3B82F6",
    settings.TIER_WATCH: "#F59E0B",
    TIER_UNRANKED: "#94A3B8",
}

DISCLAIMER = "发现候选币 · 不提供买卖建议"

# 「扫出候选之后什么时候进」的默认答案（docs 01 第 22 节）。
# 这是一次静态统计、不是实时建议，所以样本量、统计日期和「不是实时建议」三样都写进去：
# 界面上的数字容易被当成当前口径，把限制写在旁边比写在文档里更保险。
# 拆成标题 / 样本 / 条目 / 口径四段，是为了让看板按和别的菜单一致的小字排版渲染，
# 而不是塞一个蓝色提示框进去（那个框当时在几个菜单里只有一个，看着像出了错）。
ENTRY_TITLE = "入场时点"
ENTRY_SAMPLE = "30 份快照 / 438 个已到期样本 · 统计于 2026-10-08 · 静态统计，不是实时建议"
ENTRY_BULLETS = (
    "别在信号时刻全仓市价追：24h 均值 ≈ 0（强势 −0.04%），中位先吃 −7.8% 浮亏",
    "要等回踩：挂 −3% / −5% 的成交率 80% / 68%，均值 +0.52% / +1.07%",
    "别只挂回踩：没成交的那批平均 +6.55%、胜率 79%，最强的会被漏掉",
    "分批 1/3 市价 + 1/3 挂 −3% + 1/3 挂 −5%：+0.37%、胜率 48.9%",
    "4/5 观察候选是负期望，换什么入场方式都救不回来",
)
ENTRY_BASIS = (
    "口径：结算价取 T0+24h 那根 1h K 线的收盘，只换入场价。"
    "明细与统计限制见 docs/01-动量扫描器.md 第 22 节；重算用 python3 backtest.py --entry。"
)


def tier_of_filter(tier_filter: str) -> str | None:
    if tier_filter == TIER_STRONG:
        return settings.TIER_STRONG
    if tier_filter == TIER_WATCH:
        return settings.TIER_WATCH
    return None


def filter_candidates(
    candidates: Iterable[Candidate],
    tier_filter: str = TIER_ALL,
    show_data_issues: bool = False,
    query: str = "",
) -> list[Candidate]:
    needle = query.strip().lower()
    visible = [
        candidate
        for candidate in candidates
        if (show_data_issues or candidate.data_quality == "正常")
        and (not needle or _matches(candidate, needle))
    ]
    return filter_by_tier(visible, tier_filter)


def filter_by_tier(
    candidates: Iterable[Candidate], tier_filter: str = TIER_ALL
) -> list[Candidate]:
    """只按等级筛。单独拿出来，是因为标签要先用其它条件筛完再统计各档数量。"""
    wanted = tier_of_filter(tier_filter)
    if wanted is None:
        return list(candidates)
    return [candidate for candidate in candidates if candidate.tier == wanted]


def _matches(candidate: Candidate, needle: str) -> bool:
    haystack = " ".join(
        filter(
            None,
            (
                candidate.symbol,
                candidate.asset,
                candidate.name,
                candidate.coingecko_id,
                candidate.data_quality,
            ),
        )
    ).lower()
    return needle in haystack


def list_summary(count: int) -> str:
    return f"候选币 · {count}"


def scan_summary_line(result: ScanResult, *, tz: tzinfo | str | None = None) -> str:
    """候选表上面那行小字：**这一轮是什么时候扫的**（＋扫了多久，有才写）。

    第 41 节把排序规则和数据新鲜度换成了「扫描时间 + 两档数量」；第 43 节按用户要求
    只留时间和用时——两档数量在筛选标签上就有（`强势 · 4`），不用再说一遍。第 44 节
    再把「没有用时就不提用时」补上：墙钟秒是第 43 节才开始记的，老快照里没有这个字段，
    写个 `-` 只是占地方（见 `format_duration`）。

    时间口径和别处一致：数据自己的截止时间，取不到才退回扫描起始时间。
    """
    line = f"扫描 {format_local(result.end_utc or result.scan_started_utc, tz=tz)}"
    if result.duration_seconds is not None:
        line += f" · 用时 {format_duration(result.duration_seconds)}"
    return line


# 「这一轮到底有没有取到数据？」的判据。`full_computed == 0` ＝这一轮**一个候选都没算过**：
# 正常的冷清行情也会先算出候选、再按条件分档（那样 `full_computed > 0`），所以配上非空
# `errors` 基本就等于「数据源没给数据」。2026-10-11 14:37 那轮 Binance 全量 HTTP 451
# 就是这个样子——前端原来显示成「强势 0 / 观察 0」，看着像行情转冷，其实是扫描失败。
def scan_health_warning(result: ScanResult) -> str | None:
    """扫描没取到数据时的告警文案；数据正常（或只是行情冷清）返回 ``None``。

    ``errors`` 一直只写进 JSON，界面上一个字都没露过（第 45 节）。
    """
    if not result.no_data:
        return None
    return (
        f"⚠️ 这一轮没取到行情数据（{len(result.errors)} 个请求失败），"
        "下面的「0 候选」是扫描失败，不是市场没有候选。"
    )


def tier_icon(candidate: Candidate) -> str:
    """候选等级对应的图标。没法分档的（未入选）走兜底，不留空。"""
    return TIER_ICONS.get(candidate.tier, TIER_ICON_FALLBACK)


def clicked_row(click) -> int | None:
    """按钮列点击事件里的行号；没点过 / 认不出来都返回 ``None``。

    Streamlit 的按钮列点击态（``ButtonColumnClickState``）既支持属性也支持下标取值，
    只在「点击触发的那一次重跑」里存在。AppTest 和自己写的假事件对象不一定长这样，
    所以两种取值都试一遍，认不出来就当没点。
    """
    if click is None:
        return None
    row = getattr(click, "row", None)
    if row is None and isinstance(click, Mapping):
        row = click.get("row")
    if row is None:
        return None
    try:
        return int(row)
    except (TypeError, ValueError):
        return None


def candidate_menu_items(result: ScanResult | None) -> list[tuple[str, str]]:
    """币种详情切换按钮的候选名单：(交易对, 等级图标)。默认视图，和列表口径一致。"""
    if result is None:
        return []
    return [
        (candidate.symbol, tier_icon(candidate))
        for candidate in filter_candidates(result.candidates)
    ]


def tier_filter_labels(candidates: Iterable[Candidate]) -> dict[str, str]:
    """{筛选值: 标签文本}，顺序就是「全部 / 强势 / 观察」。

    数量放在**显示文本**里，不放进值里：同一个 session 里切到另一份历史快照，
    数量就变了，拿带数量的字符串当 widget 值会让上一次的选中项立刻失效。
    数量记的是「这一轮快照产出了多少」，不随搜索框变化；被数据质量过滤藏起来的
    那几个由 hidden_data_issue_note 单独说明，不在这里扣。
    """
    items = list(candidates)
    counted = Counter(candidate.tier for candidate in items)
    return {
        TIER_ALL: f"{TIER_CHIP_LABELS[TIER_ALL]} · {len(items)}",
        TIER_STRONG: f"{TIER_CHIP_LABELS[TIER_STRONG]} · {counted[settings.TIER_STRONG]}",
        TIER_WATCH: f"{TIER_CHIP_LABELS[TIER_WATCH]} · {counted[settings.TIER_WATCH]}",
    }


def selected_index(selection_rows: Sequence[int], count: int) -> int:
    """表格里选中行的下标；没选中、或下标已经越界时回到第一行。

    越界是真会发生的：勾一下「显示数据异常」少了几行，上一次的选中下标就可能指到表外。
    """
    if count <= 0 or not selection_rows:
        return 0
    index = int(selection_rows[0])
    return index if 0 <= index < count else 0


def picked_index(candidates: Sequence[Candidate], picked_symbol: str | None) -> int:
    """横排币种标签选中的那个币，在列表里的下标。

    换筛选条件后，上一次选的币可能已经不在当前列表里：Streamlit 这时会把单选重置成
    第一个选项，所以「找不到」兜成第一行，和单选自己的行为对齐。详情面板永远有内容。
    """
    if not picked_symbol:
        return 0
    for index, candidate in enumerate(candidates):
        if candidate.symbol == picked_symbol:
            return index
    return 0


# 图表里要画的两个指标：(Candidate 上的字段, 格式化函数, 面板标题)。
# 顺序就是图上从上到下的顺序，也是它们在表格里的列序。
CHART_METRICS = (
    ("change_24h_pct", format_pct, "滚动 24 小时涨幅"),
    ("rvol50", format_rvol, "RVOL50（放量倍数）"),
)


# 单币页对照图里「基准」那一行的标签。它不是交易对，所以不用符号，直接写中文。
PEER_ROW_LABEL = "同档中位数"


def _metric_rows(
    label: str, tier: str, values: dict[str, object], volume_label: str
) -> list[dict[str, object]]:
    """一个「交易对标签」底下的两行（每个指标一行）。

    `chart_rows` 和 `comparison_rows` 共用：两个入口产出的列必须一模一样，
    `_candidate_bar_chart` 才不用关心数据是从哪来的。
    """
    return [
        {
            "交易对": label,
            "等级": tier,
            "指标": title,
            "数值": values[attribute],
            "数值标签": format_value(values[attribute]),
            "成交额标签": volume_label,
        }
        for attribute, format_value, title in CHART_METRICS
    ]


def chart_rows(candidates: Iterable[Candidate]) -> list[dict[str, object]]:
    """候选图表的数据：**一个币 × 一个指标**一行（长表）。

    一行两根柱，Altair 的错位（`yOffset`）只能按列切，所以要先摊平。

    列名直接用中文，和表格、详情卡片保持一致——同一份数据在界面上不该出现两套叫法。
    格式化文本单独成列，是因为 Altair 的数据标签只能印字段值，没法现算。
    """
    return [
        row
        for candidate in candidates
        for row in _metric_rows(
            # 第 54 节：横轴标签和 tooltip 只显示资产代码。
            display_symbol(candidate.symbol),
            candidate.tier or TIER_UNRANKED,
            {attribute: getattr(candidate, attribute) for attribute, _, _ in CHART_METRICS},
            format_usd(candidate.quote_volume_24h_usd),
        )
    ]


def tier_peers(candidate: Candidate, candidates: Iterable[Candidate]) -> list[Candidate]:
    """和这只币同档的那些候选（含它自己）。"""
    tier = candidate.tier or TIER_UNRANKED
    return [c for c in candidates if (c.tier or TIER_UNRANKED) == tier]


def comparison_rows(
    candidate: Candidate, candidates: Iterable[Candidate]
) -> list[dict[str, object]]:
    """单币页的对照图：**本币一行 + 同档中位数一行**（每行两个指标）。

    单币页原来把当天所有候选都画出来（其余压暗）。那是把「扫描结果」页那张图
    又摊了一遍，而这一页要回答的只有一个问题：**这只币比同档的典型值强多少**。

    用中位数而不是均值：候选里常出现 +80% 这种极端值，均值会被一只币带跑偏。
    同档一个有效数字都没有时就不画基准行——只剩本币一行，也比编一个数出来强。
    """
    tier = candidate.tier or TIER_UNRANKED
    rows = _metric_rows(
        display_symbol(candidate.symbol),
        tier,
        {attribute: getattr(candidate, attribute) for attribute, _, _ in CHART_METRICS},
        format_usd(candidate.quote_volume_24h_usd),
    )

    medians: dict[str, object] = {}
    for attribute, _, _ in CHART_METRICS:
        values = [
            value
            for value in (getattr(peer, attribute) for peer in tier_peers(candidate, candidates))
            if value is not None
        ]
        medians[attribute] = median(values) if values else None

    if all(value is not None for value in medians.values()):
        rows += _metric_rows(PEER_ROW_LABEL, tier, medians, format_usd(None))
    return rows


def chronological(results: Iterable[ScanResult]) -> list[ScanResult]:
    """按**内容里的扫描时间**排一遍。

    调用方给的一般是文件名顺序，而文件名是「什么时候跑的这次任务」，不是「这份数据是
    哪一轮的」——`harvest_history.py` 回填老时段时两者就错开了（2026-10-06 跑的任务里
    装着 2026-09-21 的数据）。不错开的时候排序是恒等变换；错开的时候它决定价格走势那条线
    往哪折：线按数据顺序连，顺序错了就会出现「从 10-06 跌回 09-21 再涨回 10-09」
    这种根本不存在的暴涨暴跌。

    只按字符串排：`end_utc` 是固定格式的 ISO8601，字典序就是时间序。
    """
    return sorted(results, key=chronological_key)


def chronological_key(result: ScanResult) -> str:
    """一份快照在时间线上的位置。缺 `end_utc` 的老快照退回扫描起始时间。"""
    return result.end_utc or result.scan_started_utc or ""


def chart_time_label(
    result: ScanResult, *, with_date: bool = True, tz: tzinfo | str | None = None
) -> str:
    """图表横轴用的时间标签：本地时区（和指标卡、日志行同源）。

    横轴用**预先格式化的字符串**而不是时间戳：Vega 那边渲染时间轴时是否按 UTC 走，
    取决于浏览器和配置，同一个界面里出现两套时区比横轴等距更糟。所以时区换算留在
    Python 这边一次做完（第 21 节），代价是横轴按等距排列、不体现真实间隔。
    """
    return format_local(
        result.end_utc or result.scan_started_utc, with_date=with_date, tz=tz
    )


# 第 51 节从 5 调到 10：「上榜最多」那一行要满一点；币种不够多时按实际数量输出。
TOP_SYMBOL_COUNT = 10


def symbol_scan_counts(results: Sequence[ScanResult]) -> Counter:
    """交易对 → 它在语料里上过几轮榜。

    调用方给的应当是**语料**（`data/history/`），不含每小时被覆盖的当前读数——
    所以「这一轮才冒出来」的新面孔数出来是 0，那正是「新面孔」的意思（第 46 节）。

    口径和 `top_symbols` 完全一样，那边是它的 `most_common(n)`；这里是按交易对取用
    （候选表那列「出现次数」要一行一行查，不是取前几名）。
    """
    return Counter(
        candidate.symbol for result in results for candidate in result.candidates
    )


def top_symbols(
    results: Sequence[ScanResult], limit: int = TOP_SYMBOL_COUNT
) -> list[tuple[str, int]]:
    """上过榜次数最多的交易对：``[(交易对, 出现在多少份快照里)]``。

    并列时不按字母序，按第一次上榜的先后——``Counter`` 保序，读起来更稳定，也省得
    解释「为什么今天和昨天的顺序不一样」。
    """
    return symbol_scan_counts(results).most_common(limit)


def history_stat_lines(
    results: Sequence[ScanResult], *, tz: tzinfo | str | None = None
) -> tuple[str, ...]:
    """历史快照的汇总：份数 / 跨度 / 候选总量 / 每轮平均 / 上榜最多的几个币。

    调用方传进来的应当是**语料**（`data/history/`），不是「看板能翻的全部快照」——
    后者还含一份每小时被覆盖的当前读数（第 46 节，见 app.py 的 `_statistics_corpus`）。
    """
    if not results:
        return ("还没有历史快照。",)

    ordered = chronological(results)
    first = format_local(ordered[0].end_utc or ordered[0].scan_started_utc, tz=tz)
    last = format_local(ordered[-1].end_utc or ordered[-1].scan_started_utc, tz=tz)
    total = sum(len(result.candidates) for result in ordered)

    # 第 48 节起精简成两段：「强势 / 观察」数量删掉（候选数量图本身就是两档堆叠，
    # 界面不用再说一遍）；起止和累计并进同一行，少占一屏。
    lines = [
        f"共 {len(ordered)} 份历史快照 · {first} → {last}"
        f" · 累计候选 {total} · 每轮平均 {total / len(ordered):.1f}",
    ]
    top = top_symbols(ordered)
    if top:
        # 第 54 节：只显示资产代码，不带计价币后缀。
        lines.append(
            "上榜最多：" + " · ".join(f"{display_symbol(symbol)}×{count}" for symbol, count in top)
        )
    return tuple(lines)


# 柱状图里那根柱子绑的字段名：点选事件带着它回来，用来定位是哪一份快照。
BATCH_KEY_FIELD = "批次键"
# 「现在看的是哪一根柱子」。落在图上只是一个透明度编码，但它回答的是「点完之后我在哪」
# ——30 多根柱子长得差不多，不给个记号就得回头找侧边栏那句「第 N / M 批」。
BATCH_ACTIVE_FIELD = "当前批次"
BATCH_ACTIVE_VALUE = "当前"


def history_trend_rows(
    results: Sequence[ScanResult],
    *,
    active_index: int | None = None,
    tz: tzinfo | str | None = None,
) -> list[dict[str, object]]:
    """每轮快照一行：时间 + 两档候选数量。给「候选数量随时间」那张柱状图用。

    ``批次键`` 是给柱形点选用的稳定标识（点一根柱子跳到那一轮）。它不显示、也不进
    tooltip，只用来把事件里的选中值和具体的快照对上——横轴那个「快照时间」是给人看的
    标签，理论上两份快照可能撞上同一分钟，所以不能拿它当键。

    ``active_index`` ＝当前正看着第几批（按**排好序之后**的位置数）：那一行标成 ``当前``，
    图上画满色、其余压暗。不传（或认不出来）就全部标成「其它」，图照画。
    """
    return [
        {
            "快照时间": chart_time_label(result, tz=tz),
            "时间详情": format_local(result.end_utc or result.scan_started_utc, tz=tz),
            BATCH_KEY_FIELD: batch_key(result),
            BATCH_ACTIVE_FIELD: (
                BATCH_ACTIVE_VALUE if position == active_index else "其它"
            ),
            "强势候选": result.strong_count,
            "观察候选": result.watch_count,
        }
        for position, result in enumerate(chronological(results))
    ]


def batch_key(result: ScanResult) -> str:
    """一份快照的稳定标识：数据自身的时间戳（不是文件名，见第 30 节）。"""
    return result.end_utc or result.scan_started_utc or ""


def selected_batch_key(event, field: str = BATCH_KEY_FIELD) -> str | None:
    """柱形点选事件里选中的批次键；没点选返回 ``None``。

    Vega-Lite 的 selection store 结构取决于参数怎么定义（这里是 ``fields=[批次键]``），
    Streamlit 原样透传，外面还可能套一层。所以不去猜形状，递归找第一个带这个字段的
    映射——比按某个假想的结构去索引稳。
    """
    return _first_field_value(_event_selection(event), field)


def _event_selection(event):
    if event is None:
        return None
    selection = getattr(event, "selection", None)
    if selection is None and isinstance(event, Mapping):
        selection = event.get("selection")
    return selection


def _first_field_value(payload, field: str) -> str | None:
    if isinstance(payload, Mapping):
        value = payload.get(field)
        if isinstance(value, str):
            return value
        children = payload.values()
    elif isinstance(payload, (list, tuple)):
        children = payload
    else:
        return None
    for child in children:
        found = _first_field_value(child, field)
        if found is not None:
            return found
    return None


def symbol_history_rows(
    results: Sequence[ScanResult], symbol: str, *, tz: tzinfo | str | None = None
) -> list[dict[str, object]]:
    """某个交易对在各轮快照里的价格。

    没出现的快照**不占位、也不补 0**：补 0 会把「这轮没扫出来」画成「价格跌到 0」，
    那是图表最容易骗人的地方。
    """
    rows: list[dict[str, object]] = []
    for result in chronological(results):
        for candidate in result.candidates:
            if candidate.symbol == symbol:
                rows.append(
                    {
                        "快照时间": chart_time_label(result, tz=tz),
                        "时间详情": format_local(
                            result.end_utc or result.scan_started_utc, tz=tz
                        ),
                        "价格": candidate.price,
                        "价格标签": format_price(candidate.price),
                        # 涨幅和 RVOL 是给「币种信息」页那张历史表用的（第 42 节）；
                        # 走势图的 tooltip 不取这两项。
                        "滚动24h涨幅": format_pct(candidate.change_24h_pct),
                        "RVOL50": format_rvol(candidate.rvol50),
                        "等级": candidate.tier or TIER_UNRANKED,
                    }
                )
                break
    return rows


def symbol_history_table_rows(rows: Sequence[Mapping]) -> list[dict[str, object]]:
    """`symbol_history_rows()` 的结果 → 一张给人看的表：哪一轮扫到的、什么价。

    「币种信息」页要把这只币**之前所有扫到的轮次**列出来（第 42 节）：图看形状，
    表查具体是哪一轮、当时什么价位。所以表里用完整时间（`时间详情`），不是图上那个
    只到分钟的横轴标签。
    """
    return [
        {
            "扫描时间": row["时间详情"],
            "价格": row["价格标签"],
            "滚动24h涨幅": row["滚动24h涨幅"],
            "RVOL50": row["RVOL50"],
            "候选等级": row["等级"],
        }
        for row in rows
    ]


def symbol_history_note(count: int) -> str | None:
    """历史点太少时的说明；够画走势就返回 None。

    一个点的「走势图」比不画更容易误导，所以宁可只留一句话。
    """
    if count <= 0:
        return "最近的历史快照里没有这只币，画不出走势。"
    if count == 1:
        return "这只币只在最近 1 轮快照里出现过，画不出走势——等它再被扫出来几次。"
    return None


def detail_metrics(candidate: Candidate) -> list[tuple[str, str]]:
    """详情面板顶部那排指标。口径和列表里的列完全一致，不另起一套。"""
    return [
        ("当前价格", format_price(candidate.price)),
        ("滚动24h涨幅", format_pct(candidate.change_24h_pct)),
        ("RVOL50", format_rvol(candidate.rvol50)),
        ("流通市值", format_usd(candidate.market_cap_usd)),
        ("24h成交额", format_usd(candidate.quote_volume_24h_usd)),
        ("相对BTC强度", format_pp(candidate.rel_strength_pp)),
    ]


def entry_plan_rows(plan) -> list[dict[str, str]]:
    """入场计划表：一档一行。``plan`` 是 ``services.plan_service.EntryPlan``。"""
    return [
        {
            "档位": tranche.label,
            "价格": format_price(tranche.price),
            "金额": format_usd(tranche.notional_usd),
            "数量": format_quantity(tranche.quantity),
        }
        for tranche in plan.tranches
    ]


def entry_plan_caption(plan) -> str:
    return (
        f"均价 {format_price(plan.average_entry)} · 止损 {format_price(plan.stop_price)}"
        f" · 总仓位 {format_usd(plan.notional_usd)} · 止损打满亏 {format_usd(plan.risk_usd)}"
        f"（受「{plan.binding}」约束）"
    )


def entry_plan_source_note(
    plan, end_utc: str | None, *, tz: tzinfo | str | None = None
) -> str:
    """挂单价锚定的是扫描时刻的价格，不是实时价——这条必须写在界面上。"""
    return (
        f"挂单价锚定扫描时刻的价格 {format_price(plan.base_price)}"
        f"（数据截止 {format_local(end_utc, tz=tz)}），不是实时价，隔久了要按现价重算。"
        "分批口径来自 docs 23 的实测：1/3 市价 + 1/3 挂 -3% + 1/3 挂 -5% "
        "是唯一「追高被套」和「系统性踏空」都不极端的方案。"
    )


def entry_plan_assumptions() -> str:
    """把仓位参数摊开写明——它是起点假设，不是调优结果。"""
    return (
        "止损距离和风险百分比都是起点假设（settings 里的 PLAN_* 常量），没有调优过；"
        f"净值默认 {format_usd(settings.PLAN_EQUITY_USD)}、"
        f"单笔风险 {settings.PLAN_RISK_PER_TRADE_PCT:g}%、"
        f"最多同时 {settings.PLAN_MAX_POSITIONS} 笔。"
    )


def tier_badge(candidate: Candidate) -> tuple[str, str]:
    """(徽章文本, 颜色)。等级是空的就写「未入选」，留白会让人以为界面坏了。"""
    return candidate.tier or TIER_UNRANKED, TIER_BADGE_COLORS.get(
        candidate.tier, TIER_BADGE_FALLBACK
    )


def binance_trade_url(candidate: Candidate) -> str:
    return (
        f"https://www.binance.com/zh-CN/trade/{candidate.asset}_{settings.QUOTE_ASSET}"
    )


def clamp_index(index: int, count: int) -> int:
    """把下标夹进 `[0, count-1]`；空集合回 0。

    历史页翻批次时用：新扫一轮、或把 session 里存的下标带到了另一台数据上，下标都可能
    越界，那时该看到的是一头一尾，不是空页面。
    """
    if count <= 0:
        return 0
    return min(max(0, int(index)), count - 1)


NO_RESULT = "还没有扫描结果。第一次使用请点「立即扫描」。"


def hidden_data_issue_note(
    candidates: Iterable[Candidate], show_data_issues: bool
) -> str | None:
    """默认过滤掉数据异常资产时，告诉用户被藏了几个，别让人以为扫描没结果。"""
    if show_data_issues:
        return None
    hidden = sum(1 for c in candidates if c.data_quality != DATA_QUALITY_OK)
    if not hidden:
        return None
    return f"另有 {hidden} 个资产因数据质量异常未显示，勾选「显示数据异常资产」查看。"


# 定时任务每天 08:00 覆盖 latest_scan.json（第 49 节）。超过一天没出新快照就该提醒——
# 截图拿到「今天 08:00 失败、明天才知道」那种空窗期外的旧数据，会以为是实时行情。
STALE_AFTER_HOURS = 26


def freshness_note(result: ScanResult, *, now: datetime | None = None) -> str | None:
    """最新一批距今超过 `STALE_AFTER_HOURS` 时的提醒；新鲜就返回 ``None``。

    比的是**数据时间**（`end_utc`，取不到退回 `scan_started_utc`）和现在（UTC），
    不是文件 mtime——手动复制文件会把时间戳带乱。``now`` 留给测试注入。
    """
    stamp = result.end_utc or result.scan_started_utc
    if not stamp:
        return None
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    when = when.astimezone(timezone.utc)
    now = now or datetime.now(timezone.utc)
    age_hours = (now - when).total_seconds() / 3600
    if age_hours < STALE_AFTER_HOURS:
        return None
    return (
        f"最新一次扫描是 {age_hours:.0f} 小时前（数据截止 {stamp[:16]}），"
        f"超过 {STALE_AFTER_HOURS} 小时没有新快照，数据可能已过期。"
    )


def batch_position_line(
    index: int, total: int, result: ScanResult, *, tz: tzinfo | str | None = None
) -> str:
    """「第 N / M 批」这一行：看的是哪一轮、数据截止到什么时候。

    以前印的是快照的**完整绝对路径**（又长又没人看得懂，见 git 里那版
    `snapshot_notice`），后来还带「强势 / 观察」各几条——候选数量图本身就是两档
    堆叠，界面不用再说一遍（第 48 节）。「不是最新一批」由 `_scan_notes` 拼在
    合并行（含历史统计）的末尾（第 51 节），这里不再管。
    """
    as_of = format_local(result.end_utc or result.scan_started_utc, tz=tz)
    return f"第 {index + 1} / {total} 批 · 数据截止 {as_of}"


def candidate_rows(candidates: Sequence[Candidate]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for candidate in candidates:
        rows.append(
            {
                TRADE_PAIR_COLUMN: candidate.symbol,
                "资产代码": candidate.asset,
                "项目名称": candidate.name,
                "等级": candidate.tier or "未入选",
                "当前价格": format_price(candidate.price),
                "滚动24h涨幅": format_pct(candidate.change_24h_pct),
                "RVOL50": format_rvol(candidate.rvol50),
                "流通市值": format_usd(candidate.market_cap_usd),
                "24h成交额": format_usd(candidate.quote_volume_24h_usd),
                "BTC滚动24h涨幅": format_pct(candidate.btc_change_24h_pct),
                "相对BTC强度": format_pp(candidate.rel_strength_pp),
                "满足条件数量": candidate.score_text,
                "数据质量状态": candidate.data_quality,
                "Binance现货核验": binance_trade_url(candidate),
            }
        )
    return rows


def condition_rows(candidate: Candidate) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for index, condition in enumerate(candidate.conditions):
        rows.append(
            {
                "条件": f"{index}. {condition.label}",
                "原始值": PLACEHOLDER if condition.raw_value is None else f"{condition.raw_value:g}",
                "阈值": condition.threshold_text,
                "是否通过": "通过" if condition.passed else "未通过",
            }
        )
    return rows


BLOCKING_LABEL = "已命中"
ADVISORY_LABEL = "观察项"


def veto_rows(candidate: Candidate) -> list[dict[str, str]]:
    """命中 / 数据不足 / 通过三段。观察项单列成「观察项」，不写成「已命中」。"""
    rows = [
        {"状态": ADVISORY_LABEL if is_advisory(hit.code) else BLOCKING_LABEL,
         "代码": hit.code, "说明": hit.detail}
        for hit in candidate.veto
        if hit.status == STATUS_TRIGGERED
    ]
    rows += [
        {"状态": "数据不足", "代码": hit.code, "说明": hit.detail}
        for hit in candidate.veto
        if hit.status == STATUS_UNKNOWN
    ]
    rows += [
        {"状态": "通过", "代码": hit.code, "说明": hit.detail}
        for hit in candidate.veto
        if hit.status == STATUS_PASSED
    ]
    return rows


def detail_header(candidate: Candidate) -> str:
    parts = [f"Binance: {candidate.symbol}"]
    parts.append(f"CoinGecko ID: {candidate.coingecko_id or '未映射'}")
    parts.append(f"当前价格: {format_price(candidate.price)} {settings.QUOTE_ASSET}")
    return " · ".join(parts)
