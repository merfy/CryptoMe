# CryptoMe 公开网站演进路线图 (Public Roadmap)

本文档规划 `CryptoMe` 从个人本地量化工作台向多用户公开加密货币量化分析网站演进的 4 个阶段，指导数据库建模、权限边界、后台调度、核心产品模块与海外节点生产部署。

---

## Phase 1 — 后台定时引擎 + SSE 自动推送 + 公开只读加固（已落地）

**目标**：彻底解耦“上游数据抓取”与“用户请求”，无论多少并发用户访问，外部 API 只由后台定时任务统一抓取一份；前端无需手动刷新即可实时同步。

- **运行时配置与边界**（`packages/crypto_core/runtime_config.py`）：
  - `CRYPTOME_PUBLIC_MODE=true` 开启公开只读模式（本地默认 `false` 保留全部手动按钮）。
  - `CRYPTOME_ADMIN_TOKEN` 支持管理员通过 `X-Admin-Token` 头执行受限操作。
  - 可配置调度开关 `CRYPTOME_ENABLE_SCHEDULER` 及各任务刷新间隔。
- **后台定时调度与事件总线**（`packages/crypto_core/scheduler.py`）：
  - `BackgroundScheduler` 定时执行：行情总览（60s）、中英资讯（180s）、动量扫描（1800s）、资金费率同步（3600s），同一任务并发防重入、单次失败隔离不中断调度器。
  - `TopicEventBus` 为前端推送轻量版本通知，前端 `useLiveUpdates` 通过 `EventSource(/api/stream/events)` 收到事件后静默拉取新数据（断线自动重连 + 60s 降级兜底）。
- **公开接口防护**（`apps/api/security.py`）：
  - 公开模式下禁用匿名/普通用户触发全市场扫描、同步费率及强制穿透缓存刷新（返回 `403` 或静默回退缓存）。
  - 对 `/replay`、`/backtest` 等计算型 POST 接口加滑动窗口速率限制与并发信号量保护（`429` 限流）。

---

## Phase 2 — 多端 OAuth 账号体系 + 模拟盘多用户隔离 + 移动端适配（已落地）

**目标**：接入邮箱验证码 + Google / GitHub / 微信三端注册登录，建立用户私有数据隔离、独立模拟盘账本与移动端 PWA 体验。

### 1. SQLite WAL 数据表设计（预留 PostgreSQL 迁移抽象）

```sql
CREATE TABLE users (
  id TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  avatar_url TEXT,
  email TEXT,
  role TEXT NOT NULL DEFAULT 'user', -- 'user' | 'admin'
  plan TEXT NOT NULL DEFAULT 'free', -- 'free' | 'pro'
  created_at TEXT NOT NULL
);

CREATE TABLE user_identities (
  provider TEXT NOT NULL,            -- 'google' | 'github' | 'wechat' | 'email'
  provider_uid TEXT NOT NULL,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  PRIMARY KEY (provider, provider_uid)
);

CREATE TABLE user_sessions (
  session_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE user_watchlists (
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  symbol TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  sort_order INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  PRIMARY KEY (user_id, symbol)
);
```

### 2. OAuth2 Provider 抽象与微信资质说明

- **统一接口**：`OAuthProvider`（`authorize_url(state)`、`exchange_code(code)`、`fetch_profile(token)`），会话采用服务端 Session + `HttpOnly; Secure; SameSite=Lax` Cookie。
- **首期激活**：Google OAuth 与 GitHub OAuth（个人开发者免费即可申请，首期上线即可用）；可选补邮箱 OTP 登录。
- **微信登录预留**：微信开放平台网站应用扫码登录（`open.weixin.qq.com`）需企业主体认证。后端完整实现 `WeChatOAuthProvider`，默认通过 `WECHAT_APP_ID` / `WECHAT_APP_SECRET` 环境变量控制开关，拿到企业资质后填入密钥即可零改码激活。

### 3. PaperBroker 多用户隔离

- 已改造 `packages/crypto_core/execution/paper_broker.py`：采用 SQLite WAL + `user_accounts` 表与 `user_id` 列隔离 `positions`、`trades`、`equity_curve` 与个人 `stopped` 熔断状态（兼容迁移旧本地单账户数据）。
- 未登录游客可查看公共信号与市场总览；公开模式下操作模拟盘或添加自选时弹出登录引导。

### 4. 移动端接入与国内用户使用策略

针对国内用户访问习惯、手机小屏体验及应用商店/小程序合规边界，采用 **三层渐进式移动端策略**：

1. **为什么不做微信小程序 / 国内应用商店原生上架**
   - 微信小程序类目审查与国内各大安卓/苹果商店对涉及加密货币行情与衍生品工具审核极严，极易下架或无法过审。
   - 微信内嵌浏览器屏蔽 Google OAuth（`disallowed_useragent`），且微信开放平台网站应用扫码需企业主体资质（300 元/年）。
2. **第一层（已落地）：Mobile-First 响应式 Web + PWA + 邮箱 6 位验证码**
   - **免下载即开即用**：移动端（`<= 820px`）自动切换顶部状态栏 + 底部 5 Tab 导航（总览 / 扫描 / 套利 / 策略 / 模拟盘），适配刘海屏安全区（`safe-area-inset-bottom`）。
   - **PWA 桌面图标**：配置 `manifest.webmanifest` 与独立 SVG 图标，iOS Safari「添加到主屏幕」和 Android Chrome「安装应用」后即具备全屏 App 体验。
   - **全场景登录**：邮箱 6 位数字验证码在国内手机浏览器、微信内置浏览器均可直接完成注册登录，无任何环境拦截。
3. **第二层（Phase 4 重点）：Telegram Bot 推送 + Telegram Mini App（TMA）**
   - 国内加密交易者几乎全员高频使用 Telegram，且天然自带账号体系、Bot 实时异动推送与内嵌 Mini App，可直接复用同一套前端 Web UI 零重写接入。
4. **第三层（可选扩展）：Capacitor 原生壳**
   - 若未来面向海外发布独立 App，可用 Capacitor 直接将 `apps/web/dist` 打包为 APK 或海外 App Store iOS 应用。

---

## Phase 3 — 关注币种（Watchlist）驱动全模块量化体检（已落地）

**目标**：让用户自选的任意币种都能享受到全站各量化模块的统一分析。

**目标**：让用户自选的任意币种都能享受到全站各量化模块的统一分析。

1. **合规币池目录（`symbol_catalog`）**：后台定时从 Binance 现货/永续同步合规交易对白名单（过滤稳定币与杠杆代币），提供秒级搜索自动补全。
2. **按需增量数据补齐队列**：当用户关注了本地尚无日线/合约缓存的币种时，后台 Worker 将其加入「全站活跃关注池」，在限流令牌桶保护下自动拉取 `1d` K 线与合约数据并全站共享缓存。
3. **统一单币量化体检页（`/coin/:symbol`）**：
   - 现货走势 & 相对 BTC 强弱
   - 单币技术面（Donchian / 价格行为状态与止损位）
   - 动量扫描器实时逐项体检（Ross 6 条件 + 8 条一票否决明细）
   - 衍生品拥挤度（8h 归一化资金费率、基差、OI 四象限、多空比）
   - 匹配该币种的实时新闻流
4. **全站模块联动**：首页自选快览、动量扫描器「仅看自选 / 自选高亮」、策略实验室与套利选币器顶部置顶自选池。

---

## Phase 4 — 增长留存功能与海外 VPS 生产部署（已落地）

1. **差异化留存功能（全站支持游客免注册体验，登录属于可选项）**：
   - **公开历史信号胜率榜（Public Track Record）**：回溯历史扫描候选在 `+1d / +3d / +7d` 的真实胜率与平均收益。
   - **自选异动 & 每日简报订阅**：支持飞书 / 企业微信 / Discord Webhook 及 Telegram Bot 推送与实时预览。
   - **自选组合相关性与回撤体检**：计算自选池 Pearson 相关性矩阵与等权净值/回撤对比 BTC。
   - **市场方向长图分享卡**：首页一键导出高分 PNG 长图或复制文字简报。
   - **非强制注册设计**：游客可直接使用浏览器本地自选、单币量化体检、信号追踪、组合体检与模拟盘预览；仅在跨设备同步、保存云端模拟盘或开启服务端定时推送时温和引导登录。
2. **推荐生产部署架构（一键部署到海外 VPS）**：
   - **地域选择**：**新加坡 / 东京 / 香港**海外轻主机（规避国内网络阻断及美国节点对 Binance 主站的 HTTP 451 限制）。
   - **部署文件**：仓库根目录已提供 `Dockerfile`、`docker-compose.yml`、`.env.public.example` 与 `deploy/Caddyfile`（已为 `/api/stream/*` 配置 `flush_interval -1` 保障 SSE 实时推送）。
   - **启动命令**：
     ```bash
     cp .env.public.example .env.public
     # 按需填写域名、CRYPTOME_ADMIN_TOKEN、SMTP 及 OAuth 密钥，并在 deploy/Caddyfile 中将 :80 替换为你的域名
     docker compose up -d --build
     ```
   - **数据安全**：`./data` 目录挂载持久化卷，SQLite WAL 模式支撑并发读写；业务量增长后可通过 Repository 抽象平滑迁移至 PostgreSQL。
