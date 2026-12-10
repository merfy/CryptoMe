#!/usr/bin/env python3
"""Crypto Momentum Scanner — 每日扫描并推送简报到 QQ 机器人。

用法：
    python3 qq_brief.py                 # 全市场扫描 + 推送简报
    python3 qq_brief.py --dry-run       # 只扫描+格式化，不推送，打印预览
    python3 qq_brief.py --from-latest   # 直接读 data/latest_scan.json 格式化推送（不重新扫描）

标准库实现，Python 3.9+ 即可运行，无第三方依赖。

扫描走 ``main.py --json --out data/latest_scan.json``：结果会写给看板默认读的那份快照，
所以每天扫一次（LaunchAgent 08:00 触发），看板（刷新后）就能看到最新结果；同时每日首次
有效扫描也会按 UTC 日期幂等归档一份到 ``data/scanner/history/``（每天至多 1 份，保持
回测语料的一天一格语义）。补历史空档仍可调用 ``harvest_history.py``。

推送前会 best-effort 跑一遍 ``single-coin-ta/main.py analyze-scan --save``：给当轮
候选币各补一份单币技术面快照（docs/03 第 1.3 节的集成点），再把读数排成简报末尾的
「单币技术面」段落一起推出去——看板的候选表和 QQ 简报因此读的是同一批快照。这一步
失败只进日志，不影响简报照常推送；它要让简报等一会儿，所以候选多、网络慢时会晚到。

扫描失败（如 Binance 451）会在 30s 后重试最多 2 次再推失败提醒；
超时不再重试（见 ``SCAN_RETRIES``）。
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from crypto_core.models import SNAPSHOT_NAME_RE
from crypto_core.paths import REPO_ROOT, SCANNER_DATA_DIR, TA_DATA_DIR
from projects.momentum_scanner.services import formatting as fmt

# ---- 路径与凭据 ----
PROJECT_DIR = Path(__file__).resolve().parent
LATEST_SCAN = SCANNER_DATA_DIR / "latest_scan.json"
SIGNALS_DIR = TA_DATA_DIR / "signals"
TA_RESEARCH_NOTE = "单币规则未通过预注册验证，仅供研究"


def _parse_utc_moment(raw: object) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def archive_daily_history(
    latest_path: Path | None = None,
    history_dir: Path | None = None,
) -> Path | None:
    """将最新有效扫描按 UTC 日期幂等归档到 history/（同一 UTC 日只写一次）。"""
    latest = Path(latest_path) if latest_path else LATEST_SCAN
    if not latest.is_file():
        return None
    try:
        raw_text = latest.read_text(encoding="utf-8")
        payload = json.loads(raw_text)
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    if int(payload.get("scanned_symbols") or 0) <= 0:
        return None

    moment = _parse_utc_moment(payload.get("end_utc") or payload.get("scan_started_utc"))
    if moment is None:
        return None
    target_date = moment.date().isoformat()

    hdir = Path(history_dir) if history_dir else latest.parent / "history"
    if hdir.is_dir():
        for existing in hdir.glob("*.json"):
            if not SNAPSHOT_NAME_RE.match(existing.stem):
                continue
            try:
                old = json.loads(existing.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(old, dict):
                continue
            old_moment = _parse_utc_moment(old.get("end_utc") or old.get("scan_started_utc"))
            if old_moment is not None and old_moment.date().isoformat() == target_date:
                return None

    hdir.mkdir(parents=True, exist_ok=True)
    stamp = moment.strftime("%Y-%m-%dT%H%M%SZ")
    dest = hdir / f"{stamp}.json"
    dest.write_text(raw_text, encoding="utf-8")
    return dest

QQ_CONFIG = Path.home() / ".dsh" / "integrations" / "dsh-qq" / "config.json"
CREDENTIALS = Path.home() / ".dsh" / ".credentials.yaml"

MAX_LEN = 3400  # QQ 纯文本消息长度上限，防止截断
SCAN_TIMEOUT = 600  # 单次扫描超时秒数。launchd 每天一轮，卡死会让进程越叠越多
# 第 56 节：451 是代理出口被 Binance 瞬时限制（docs 49.3 实测第二次就通），扫描失败
# （非超时）隔一会重试几次再认输；超时不再重试——大概率还是超时，白烧 10 分钟。
SCAN_RETRIES = 2
RETRY_BACKOFF_SECONDS = 30
# 候选币要按需补日线归档（不在单币模块那 24 个币的池子里，得现下），所以给它比扫描
# 更宽的超时；超时就放弃这一轮，第二天还有一轮。这一步排在推送前，会推迟简报到达。
TA_TIMEOUT = 900

# 「单币技术面」段落的预算：候选再多也不让 TA 块自己把整条消息撑爆；超出的行按顺序
# 丢，整份消息仍是「候选在前、TA 在后」的手感。
TA_SECTION_BUDGET = 1500


# ---------- 格式化 ----------
def fmt_pct(x: float) -> str:
    return f"{x:+.2f}%"


def fmt_rvol(x: float) -> str:
    return f"{x:.1f}x"


def fmt_usd(x: float) -> str:
    if x >= 1e9:
        return f"${x / 1e9:.2f}B"
    if x >= 1e6:
        return f"${x / 1e6:.1f}M"
    if x >= 1e3:
        return f"${x / 1e3:.0f}K"
    return f"${x:.0f}"


def load_ta_signals(data_dir: Path | None = None) -> list[dict]:
    base = Path(data_dir) if data_dir else SIGNALS_DIR
    if not base.is_dir():
        return []
    snapshots: list[dict] = []
    for path in base.glob("*/*.json"):
        if not SNAPSHOT_NAME_RE.match(path.stem):
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and payload.get("symbol"):
            snapshots.append(payload)
    snapshots.sort(key=lambda item: float(item.get("as_of_ms") or 0), reverse=True)
    return snapshots


def _format_ta_cell(snapshot: dict) -> str:
    regime = snapshot.get("regime") or {}
    signal = snapshot.get("signal") or {}
    state = regime.get("state") or "未知"
    triggered = "已触发" if signal.get("triggered") else "未触发"
    stop_pct = signal.get("stop_distance_pct")
    if isinstance(stop_pct, (int, float)):
        return f"{state} · {triggered} · 止损 {abs(stop_pct):.2f}%"
    return f"{state} · {triggered}"


def read_ta_index() -> dict[str, dict]:
    """读单币快照，按交易对索引成 `{symbol: 最新快照}`。"""
    try:
        index: dict[str, dict] = {}
        for snap in load_ta_signals():
            sym = snap.get("symbol")
            if sym and sym not in index:
                index[str(sym)] = snap
        return index
    except Exception as exc:  # noqa: BLE001
        print(f"读取单币技术面快照失败，本轮简报不含 TA（{exc}）", file=sys.stderr)
        return {}


def build_ta_section(symbols: list[str], index: dict[str, dict]) -> list[str]:
    """单币技术面段落的行：`<SYMBOL> <状态 · 触发与否 · 止损 x%>（YYYY-MM-DD）`。"""
    rows: list[str] = []
    for symbol in symbols:
        snapshot = index.get(symbol)
        if not snapshot:
            continue
        reading = _format_ta_cell(snapshot)
        as_of = ""
        ms = snapshot.get("as_of_ms")
        if isinstance(ms, (int, float)) and ms:
            moment = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
            as_of = f"（{moment.astimezone().strftime('%m-%d')}）"
        rows.append(f"{symbol} {reading}{as_of} · {TA_RESEARCH_NOTE}")
    if not rows:
        return []
    lines = ["", "📊 单币技术面"]
    lines.extend(rows)
    return lines


def _fit_block(block: list[str], budget: int) -> list[str]:
    """按整行装块，超预算就丢尾行。返回的行总长（含换行）不超过 ``budget``。"""
    kept: list[str] = []
    size = 0
    for ln in block:
        if size + len(ln) + 1 > budget:
            break
        kept.append(ln)
        size += len(ln) + 1
    return kept


def build_briefing(data: dict, ta_index: dict[str, dict] | None = None) -> str:
    """把快照 JSON 排版成手机友好的中文简报（纯文本）。"""
    counts = data.get("counts", {})
    cands = data.get("candidates", [])
    btc = data.get("btc_change_24h_pct")
    end_utc = data.get("end_utc") or data.get("scan_started_utc")

    lines: list[str] = []
    lines.append("━━━ 加密动量扫描 · 简报 ━━━")
    if end_utc:
        try:
            t = datetime.fromisoformat(str(end_utc).replace("Z", "+00:00"))
            # 不印「（本地）」：整份简报只有一个时间，标了反而让人怀疑别处还有别的时区。
            lines.append(f"时间：{t.astimezone().strftime('%m-%d %H:%M')}")
        except ValueError:
            pass
    lines.append(f"扫描：{counts.get('scanned', 0)} 个交易对")
    if btc is not None:
        lines.append(f"BTC 24h：{fmt_pct(btc)}")

    strong = [c for c in cands if c.get("tier") == "强势候选"]
    watch = [c for c in cands if c.get("tier") == "观察候选"]
    lines.append("")
    lines.append(f"🟢 强势候选 {len(strong)} 条")
    for c in strong:
        lines.append(
            f"{c.get('symbol')} {c.get('name', '')}"
            f" · 现价 {fmt.format_price(c.get('price'))}"
            f" · 24h {fmt_pct(c.get('change_24h_pct') or 0)}"
            f" · RVOL50 {fmt_rvol(c.get('rvol50') or 0)}"
            f" · 市值 {fmt_usd(c.get('market_cap_usd') or 0)}"
            f" · 成交 {fmt_usd(c.get('quote_volume_24h_usd') or 0)}"
            f" · 跑赢BTC {fmt_pct(c.get('rel_strength_pp') or 0)}"
        )
        veto_hits = [v.get("code") for v in c.get("veto", []) if v.get("status") == "blocked"]
        if veto_hits:
            lines.append(f"  ⚠ 一票否决：{'、'.join(veto_hits)}")
    if not strong:
        lines.append("（无）")

    lines.append("")
    lines.append(f"🟡 观察候选 {len(watch)} 条")
    for c in watch:
        lines.append(
            f"{c.get('symbol')} {c.get('name', '')}"
            f" · 现价 {fmt.format_price(c.get('price'))}"
            f" · 24h {fmt_pct(c.get('change_24h_pct') or 0)}"
            f" · RVOL50 {fmt_rvol(c.get('rvol50') or 0)}"
            f" · 跑赢BTC {fmt_pct(c.get('rel_strength_pp') or 0)}"
        )
    if not watch:
        lines.append("（无）")

    issues = counts.get("data_issue", 0)
    ex_tok = counts.get("excluded_tokenized", 0)
    notes = []
    if issues:
        notes.append(f"数据异常/映射未知 {issues}")
    if ex_tok:
        notes.append(f"剔除代币化资产 {ex_tok}")
    if notes:
        lines.append("")
        lines.append("📋 " + " · ".join(notes))

    # 单币技术面段落排在最后，且**先按它自己的预算装好再拼**：候选再多也只能把候选那
    # 段挤短，不会把 TA 整段挤没（一段单独的字符串没法按行参与裁剪，先装好才干净）。
    ta_block: list[str] = []
    if ta_index:
        symbols = [str(c.get("symbol")) for c in cands if c.get("symbol")]
        ta_block = _fit_block(build_ta_section(symbols, ta_index), TA_SECTION_BUDGET)
        lines.extend(ta_block)

    msg = "\n".join(lines)
    # 超长时按整行裁剪，保证每行完整、不截断；TA 块整段保留，缺口从候选那段落补
    if len(msg) > MAX_LEN:
        body_budget = MAX_LEN - sum(len(ln) + 1 for ln in ta_block)
        kept = _fit_block(lines[: len(lines) - len(ta_block)], body_budget) + ta_block
        msg = "\n".join(kept)
    return msg


# ---------- 凭据与 QQ 推送 ----------
def load_app_secret(secret_ref: str | None = None) -> str:
    """从 credentials.yaml 读取 QQ 机器人 appSecret（只读，不外发）。

    配置里给了 ``secretRef`` 时只取同名凭据，避免同文件存在多个 QQ 机器人时选错
    appSecret。未给引用时保留旧的 IM 通道优先逻辑，兼容既有部署。
    """
    if not CREDENTIALS.exists():
        raise FileNotFoundError(f"凭据文件不存在：{CREDENTIALS}")
    found: dict[str, str] = {}
    for line in CREDENTIALS.read_text(encoding="utf-8").splitlines():
        m = re.match(
            r"^\s*(im_connect_qq_[A-Za-z0-9_]+_appSecret|DSH_QQBOT_APP_SECRET_[A-Za-z0-9]+)\s*:\s*(.+?)\s*$",
            line,
        )
        if m:
            found[m.group(1)] = m.group(2).strip()
    if secret_ref:
        if secret_ref in found:
            return found[secret_ref]
        raise RuntimeError(f"credentials.yaml 中找不到配置引用的 QQ 机器人 appSecret：{secret_ref}")
    # 未提供引用时优先 IM 通道凭据。
    for key, value in found.items():
        if key.startswith("im_connect_qq_"):
            return value
    if found:
        return next(iter(found.values()))
    raise RuntimeError("credentials.yaml 中找不到 QQ 机器人 appSecret")


# QQ 规定 msg_seq 必须是 1~65535 的正整数。
MSG_SEQ_MAX = 65535


def next_msg_seq() -> int:
    """给这次推送挑一个合法的 msg_seq。

    - 写死常数：同一时间窗内的后续推送会被平台当重复丢掉。
    - `int(time.time())` 是十位数；`Date.now() ^ rand` 这类写法还会被截成 32 位
      有符号整数而变成负数——两种都会被 QQ 以 `40011000` 拒绝。
      （口径来自 DSH 侧 `news-digest/scripts/send_digest.mjs` 2026-10-09 的修复。）

    取 1~65535 内的随机数：既落在合法区间，小时级的推送频率下也基本不会撞上。
    """
    return 1 + ((int(time.time()) + random.randrange(MSG_SEQ_MAX + 1)) % MSG_SEQ_MAX)


def get_access_token(app_id: str, app_secret: str) -> str:
    body = json.dumps({"appId": app_id, "clientSecret": app_secret}).encode("utf-8")
    req = urllib.request.Request(
        "https://bots.qq.com/app/getAppAccessToken",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    token = payload.get("access_token")
    if not token:
        raise RuntimeError(f"获取 access_token 失败：{payload}")
    return token


def send_qq_message(app_id: str, app_secret: str, openid: str, content: str) -> str:
    token = get_access_token(app_id, app_secret)
    body = json.dumps(
        {"content": content, "msg_type": 0, "msg_seq": next_msg_seq()}
    ).encode("utf-8")
    url = f"https://api.sgroup.qq.com/v2/users/{openid}/messages"
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"QQBot {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return str(payload.get("id", payload))


def get_bot_config() -> dict:
    cfg = json.loads(QQ_CONFIG.read_text(encoding="utf-8"))
    bot = cfg["bots"][0]
    return {
        "app_id": bot["appId"],
        "openid": bot["ownerUserOpenid"],
        "secret_ref": bot.get("secretRef"),
    }


# ---------- 失败提醒 ----------
def notify_failure(reason: str, *, dry_run: bool) -> None:
    """扫描没跑出数据时往 QQ 吱一声——否则失败只躺在日志里，没人天天翻日志。

    只说不合适的话，不套简报格式（简报是给「有候选」准备的，硬套只会发出一份
    「强势候选 0 条」的假简报，那是第 45 节刚堵上的坑）。`--dry-run` 只打印不推送。
    """
    text = "⚠️ 加密动量扫描失败\n\n" + reason.strip()
    if dry_run:
        print(f"（--dry-run：本该推送失败提醒）\n{text}")
        return
    try:
        bot = get_bot_config()
        app_secret = load_app_secret(bot.get("secret_ref"))
        msg_id = send_qq_message(bot["app_id"], app_secret, bot["openid"], text)
        print(f"✅ 失败提醒已推送，msg id = {msg_id}")
    except Exception as exc:
        print(f"❌ 失败提醒也没推出去：{exc}", file=sys.stderr)


# ---------- 单币技术面 ----------
def run_ta_batch(*, dry_run: bool) -> dict[str, dict]:
    if dry_run:
        print("（--dry-run：跳过单币技术面批量分析）")
        return {}
    print("给候选币补单币技术面快照…")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "projects.single_coin_ta.main", "analyze-scan", "--save"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=TA_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        print(f"单币技术面批量分析超时（{TA_TIMEOUT}s），本轮跳过", file=sys.stderr)
        return {}
    for line in (proc.stdout or "").strip().splitlines()[-10:]:
        print(line)
    if proc.returncode != 0:
        print(f"单币技术面批量分析退出码 {proc.returncode}（不影响简报）", file=sys.stderr)
        for line in (proc.stderr or "").strip().splitlines()[-5:]:
            print(line, file=sys.stderr)
        return {}
    return read_ta_index()


# ---------- 主流程 ----------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="每日扫描并推送简报到 QQ 机器人")
    parser.add_argument("--dry-run", action="store_true", help="只格式化预览，不推送")
    parser.add_argument("--from-latest", action="store_true", help="直接读 latest_scan.json，不重新扫描")
    parser.add_argument("--include-ta", action="store_true", help="附加单币技术面研究读数（默认关闭）")
    args = parser.parse_args(argv)

    if args.from_latest:
        if not LATEST_SCAN.exists():
            reason = f"快照不存在：{LATEST_SCAN}"
            print(reason, file=sys.stderr)
            notify_failure(reason, dry_run=args.dry_run)
            return 1
        data = json.loads(LATEST_SCAN.read_text(encoding="utf-8"))
        ta_index = read_ta_index() if args.include_ta else {}
    else:
        print("运行全市场扫描…")
        data = None
        detail = ""
        for attempt in range(1, SCAN_RETRIES + 2):  # 1 次正式 + SCAN_RETRIES 次重试
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "projects.momentum_scanner.main", "--json", "--out", str(LATEST_SCAN)],
                    cwd=str(REPO_ROOT),
                    capture_output=True,
                    text=True,
                    timeout=SCAN_TIMEOUT,
                )
            except subprocess.TimeoutExpired:
                detail = f"扫描超时（{SCAN_TIMEOUT}s），已放弃这一轮"
                break
            if proc.returncode == 0:
                data = json.loads(proc.stdout)
                break
            detail = (
                f"扫描进程退出码 {proc.returncode}\n"
                f"{(proc.stderr or '扫描进程异常退出').strip().splitlines()[-1][:400]}"
            )
            if attempt <= SCAN_RETRIES:
                print(
                    f"第 {attempt} 次失败，{RETRY_BACKOFF_SECONDS}s 后重试…",
                    file=sys.stderr,
                )
                time.sleep(RETRY_BACKOFF_SECONDS)
        if data is None:
            print(f"扫描失败：{detail}", file=sys.stderr)
            notify_failure(detail, dry_run=args.dry_run)
            return 1
        if not args.dry_run:
            archived = archive_daily_history()
            if archived is not None:
                print(f"历史快照已归档：{archived.name}")
        ta_index = run_ta_batch(dry_run=args.dry_run) if args.include_ta else {}

    msg = build_briefing(data, ta_index)

    print("──── 简报预览 ────")
    print(msg)
    print(f"（{len(msg)} 字符）")

    if args.dry_run:
        print("（--dry-run：未发送）")
        return 0

    bot = get_bot_config()
    app_secret = load_app_secret(bot.get("secret_ref"))
    try:
        msg_id = send_qq_message(bot["app_id"], app_secret, bot["openid"], msg)
        print(f"✅ 已推送到 QQ，msg id = {msg_id}")
    except Exception as exc:
        print(f"❌ 推送失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
