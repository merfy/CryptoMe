# CryptoMe 架构说明（Quant Workbench v2.0）

## 1. 设计目标

CryptoMe 定位于**个人量化策略研究与模拟/实盘自动化工作台**，采用单栈 Monorepo 结构取代原有的多端口拼装方案：

- **统一内核**：行情模型、指标、风险预算仓位、子项目注册与交易风控收敛在 `packages/crypto_core/`。
- **插件化子项目**：每个研究策略或扫描工具作为 `projects/<name>/` 存在，通过 `project.py` 自动挂载进后端与前端导航。
- **单进程服务端**：`apps/api/`（FastAPI）统一提供 REST API、项目发现与构建后的前端静态页面托管。
- **统一工作台 UI**：`apps/web/`（React + TypeScript + Vite + TradingView Lightweight Charts），遵循 `docs/DESIGN.md` 的极简亮色工程风。

---

## 2. 目录分层

```text
CryptoMe/
├─ pyproject.toml                 # Python 3.12+ 统一环境（uv 管理）
├─ packages/
│  └─ crypto_core/                # 共享核心层
│     ├─ paths.py                 # 集中式数据/日志/项目路径（支持 CRYPTOME_DATA_DIR 覆盖）
│     ├─ models.py                # 统一 Candle、微秒时间戳折算、closed_candles 裁剪约定
│     ├─ http.py                  # 标准库 JSON GET/POST + gzip + 指数退避
│     ├─ market_data.py           # BinanceSpotClient（实时）+ BinanceVisionClient（归档缓存）
│     ├─ indicators.py            # SMA / 斜率 / Wilder ATR / 唐奇安 / 滚动涨幅 / RVOL50
│     ├─ risk.py                  # 风险预算仓位引擎（单笔 + 分批梯队入场）
│     ├─ registry.py              # ResearchProject / StrategyMeta 自动发现协议
│     └─ execution/               # 交易执行与硬风控
│        ├─ guardrails.py         # 最大持仓、单笔占比、日内亏损熔断、STOP 开关、实盘锁
│        ├─ broker.py             # Broker 协议与订单/持仓/净值数据契约
│        └─ paper_broker.py       # SQLite 模拟盘账本（含手续费与滑点）
├─ projects/                      # 可扩展研究子项目
│  ├─ momentum_scanner/           # 动量扫描器（Ross Crypto 6 条 + 8 条三态否决 + VetoEnricher 钩子）
│  ├─ single_coin_ta/             # 单币技术面实验室（多策略注册、叠加指标、Point-in-Time 回放）
│  ├─ tsmom_ensemble/             # 多周期趋势集成 + 波动率目标（4 组几何 EMA + 动态 Top15）
│  ├─ xs_momentum/                # 横截面动量周度轮动（动态 Top20 选 Top4 + BTC 闸门）
│  └─ funding_carry/              # 资金费率套利与拥挤度监控（1x Delta 中性吃息）
├─ apps/
│  ├─ api/                        # FastAPI 统一入口 + /api/market + /api/trading/paper/*
│  └─ web/                        # React + Vite + Lightweight Charts 工作台
├─ data/                          # 运行数据（不进 Git）
│  ├─ market/klines/              # 共享日线 CSV 缓存
│  ├─ scanner/                    # 扫描快照（latest_scan.json / history / labels）
│  ├─ ta/                         # 单币信号快照与验证报告
│  └─ trading/                    # paper_trading.db 与 STOP 紧急停止文件
├─ scripts/                       # serve.sh / dev.sh / qq_brief.py
└─ deploy/                        # macOS LaunchAgent 模板
```

---

## 3. 研究隔离与实盘护栏

1. **已证伪策略显式隔离**：`single_coin_ta` 下的 `donchian_v01`、`price_action_v02` 均在预注册检验中未达全部通过线，统一标记为 `status="research_failed"`，默认不进入每日 QQ 简报（需显式 `--include-ta`），且禁止自动推送下单。
2. **模拟盘与硬风控**：
   - 任何订单必须通过 `RiskGuardrails.check_open_order` 检查：
     - `data/trading/STOP` 文件存在时拦截全部新开仓；
     - 限制最大同时持仓数（默认 `3`）、单笔最大仓位占比（默认净值 `10%`）、单日最大已实现亏损熔断（默认 `3%`）；
     - 禁止同币重复开仓。
   - **实盘锁**：`CRYPTOME_LIVE_MODE=live` 与 `CRYPTOME_LIVE_CONFIRM="I accept the risk of trading real money"` 必须同时显式配置才允许解锁实盘通道，默认永不触发真实交易。

---

## 4. 如何新增研究子项目

未来新增研究方向（如资金费率套利、链上异动监控、多因子轮动等）时，无需改动核心路由：

1. 在 `projects/<new_slug>/` 下新建目录（含 `__init__.py`）。
2. 新建 `projects/<new_slug>/project.py`，构建 FastAPI `APIRouter` 并导出 `PROJECT = ResearchProject(...)`：

```python
from fastapi import APIRouter
from crypto_core.registry import ResearchProject, StrategyMeta

def build_router() -> APIRouter:
    router = APIRouter(tags=["my-research"])

    @router.get("/summary")
    def summary():
        return {"ok": True}

    return router

PROJECT = ResearchProject(
    id="my-research",
    title="新策略研究",
    subtitle="My Research",
    category="策略研究",
    description="一句话描述研究目标。",
    status="research_active",  # research_active | research_failed | paper_ready | live_ready
    route_prefix="/api/projects/my-research",
    ui_path="/my-research",
    order=30,
    ui_mode="strategy_lab",  # standalone | strategy_lab
    lab_kind="single_coin",  # single_coin | portfolio | None
    strategies=(
        StrategyMeta(
            id="my_strat_v1",
            name="策略 v1",
            version="v1.0",
            status="research_active",
            summary="预注册假设说明",
        ),
    ),
    router_factory=build_router,
)
```

3. 重启后端后，`crypto_core.registry.discover_projects()` 会自动发现并挂载路由到 `/api/projects/my-research/*`，同时 `/api/projects` 会自动把新项目元信息同步到前端：
   - `ui_mode="standalone"`：作为独立模块出现在左侧栏「市场与套利」下；
   - `ui_mode="strategy_lab"`：自动计入统一的「策略研究实验室」（`/lab`）记分板与标签页，保持后端目录解耦而前端视角收敛。
4. 在 `apps/web/src/pages/` 添加对应页面，并在 `apps/web/src/App.tsx`（或 `StrategyLabPage.tsx`）挂载路由即可。
