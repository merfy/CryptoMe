# CryptoMe Quant Workbench

个人量化研究、全市场动量扫描与模拟/实盘风控工作台（Python 3.12 + FastAPI + React + TradingView Lightweight Charts）。

## 保留与重构的核心模块

| 模块 | 路径 | 定位与状态 |
| --- | --- | --- |
| **共享内核** | `packages/crypto_core/` | 统一 `Candle` 模型、Binance 实时/归档双通道数据、技术指标、风险预算仓位、子项目注册中心、SQLite 模拟盘与硬风控熔断器 |
| **动量扫描器** | `projects/momentum_scanner/` | Ross Crypto 6 条筛选 + 8 条三态一票否决（含 `VetoEnricher` 扩展钩子）+ 分批入场计划 + 历史回测 + QQ 每日简报（`paper_ready`） |
| **单币技术面实验室** | `projects/single_coin_ta/` | 日线趋势唐奇安 v0.1 与价格行为 v0.2 研究平台 + point-in-time 回放；两条策略均未通过预注册门限，显式隔离为 `research_failed` |
| **多周期趋势集成** | `projects/tsmom_ensemble/` | 固定 4 组几何 EMA 集成 + 20d 波动率目标 + 动态 Top15 成交额币池（击败随机择时 `p=0.045`，因最大回撤超 35% 标记 `research_failed`，见 `docs/07-多周期趋势集成.md`） |
| **横截面动量轮动** | `projects/xs_momentum/` | 周度横截面风险调整动量 Top4 轮动 + BTC SMA50/200 闸门（5/5 折为正、Sharpe `1.567`、`p=0.005`，因 DD `48.7% > 40%` 标记 `research_failed`，见 `docs/08-横截面动量轮动.md`） |
| **资金费率套利** | `projects/funding_carry/` | 15 主流永续 1x Delta 中性吃息 + 实时拥挤度监控（5/5 预注册门限通过，CAGR `+5.72%`、Sharpe `7.201`、DD `0.50%`，`paper_ready`，见 `docs/09-资金费率套利.md`） |
| **统一后端** | `apps/api/` | 单进程 FastAPI（自动发现 `projects/*/project.py`、共享 K 线接口、模拟盘执行台、托管构建后前端） |
| **工作台前端** | `apps/web/` | React + TypeScript + Vite + TradingView Lightweight Charts 交互式 K 线与指标叠加 |

完整架构与扩展新子项目指南见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

---

## 快速启动

### 1. 安装依赖

```bash
uv sync
cd apps/web && npm install && npm run build
```

### 2. 启动统一工作台（单进程）

```bash
./scripts/serve.sh
```

打开浏览器访问 `http://127.0.0.1:8000/` 即可使用全部功能（`动量扫描器`、`单币技术面实验室`、`模拟盘 & 风控执行台`）。

开发模式（FastAPI 热重载 + Vite 热更新）：

```bash
./scripts/dev.sh
```

---

## 常用 CLI 命令

### 动量扫描器

```bash
# 全市场扫描并写入 data/scanner/latest_scan.json + data/scanner/history/
uv run python -m projects.momentum_scanner.cli scan

# 回测历史快照
uv run python -m projects.momentum_scanner.cli backtest --hours 24 --entry

# 每日 QQ 简报（默认仅推送干净的动量扫描结果；可选 --include-ta 附加研究读数）
uv run python scripts/qq_brief.py --dry-run
```

### 单币技术面实验室

```bash
# 下载/增量更新日线缓存到 data/market/klines/1d/
uv run python -m projects.single_coin_ta.cli ta download

# 离线分析单币
uv run python -m projects.single_coin_ta.cli ta analyze BTCUSDT --no-refresh

# 预注册验证（未通过退出码为 2）
uv run python -m projects.single_coin_ta.cli ta validate

# Brando 价格行为 v0.2 回放
uv run python -m projects.single_coin_ta.cli price-action replay-v2 --no-refresh --start 2021-01-01
```

---

## 测试

```bash
# Python 全量离线测试（crypto_core + momentum_scanner + single_coin_ta + api）
uv run pytest

# 前端类型检查与构建
cd apps/web && npm run build
```

---

## 数据目录与免责声明

- 所有本地历史数据均保留在 `data/`（`data/scanner/`、`data/market/klines/`、`data/ta/`、`data/trading/`），不提交至 Git。
- 本工作台仅用于个人研究与模拟交易验证，不构成任何投资建议；实盘通道默认锁定。
