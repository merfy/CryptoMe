"""Daily brief formatter and Webhook / Telegram alert dispatcher."""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping, Sequence

PostJsonFn = Callable[[str, Mapping[str, Any]], tuple[int, str]]


def _default_post_json(url: str, payload: Mapping[str, Any]) -> tuple[int, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "cryptome-workbench/2.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        return int(resp.status), resp.read().decode("utf-8", errors="replace")[:300]


def format_daily_brief_text(
    overview: Mapping[str, Any],
    watchlist_quotes: Sequence[Mapping[str, Any]] = (),
) -> str:
    regime = overview.get("regime") or {}
    macro = overview.get("macro") or {}
    fng = macro.get("fear_greed") or {}
    cb_btc = (macro.get("coinbase_premium") or {}).get("btc") or {}
    coins = {c.get("symbol"): c for c in (overview.get("core_coins") or [])}
    btc = coins.get("BTCUSDT") or {}
    eth = coins.get("ETHUSDT") or {}

    lines = [
        f"【CryptoMe 市场简报】方向：{regime.get('label', '未知')}（{regime.get('score', 0):+d}/{regime.get('max_score', 10)}）",
        f"情绪：恐惧贪婪 {fng.get('value', '-')}（{fng.get('label_zh', '-')}） · CB溢价 {cb_btc.get('premium_bps', '-')} bps",
    ]
    if btc.get("price"):
        lines.append(f"BTC ${btc['price']:,.2f} ({btc.get('change_24h_pct', 0):+.2f}%) | ETH ${eth.get('price', 0):,.2f} ({eth.get('change_24h_pct', 0):+.2f}%)")
    if watchlist_quotes:
        wl_parts = []
        for q in watchlist_quotes[:6]:
            sym = str(q.get("asset") or q.get("symbol") or "").replace("USDT", "")
            chg = q.get("change_24h_pct")
            chg_txt = f"{chg:+.2f}%" if chg is not None else "-"
            wl_parts.append(f"{sym}({chg_txt})")
        lines.append("自选跟踪：" + " · ".join(wl_parts))
    return "\n".join(lines)


def send_alert_message(
    channel: str,
    *,
    text: str,
    webhook_url: str = "",
    telegram_chat_id: str = "",
    telegram_bot_token: str | None = None,
    post_fn: PostJsonFn | None = None,
) -> tuple[bool, str]:
    poster = post_fn or _default_post_json
    ch = channel.strip().lower()

    if ch == "telegram":
        token = (telegram_bot_token or os.environ.get("CRYPTOME_TELEGRAM_BOT_TOKEN") or "").strip()
        chat_id = telegram_chat_id.strip()
        if not token:
            return (False, "服务端未配置 CRYPTOME_TELEGRAM_BOT_TOKEN")
        if not chat_id:
            return (False, "请填写 Telegram Chat ID")
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        try:
            status, body = poster(url, {"chat_id": chat_id, "text": text})
            if 200 <= status < 300:
                return (True, "Telegram 推送成功")
            return (False, f"Telegram 返回 HTTP {status}: {body}")
        except Exception as exc:  # noqa: BLE001
            return (False, f"Telegram 发送失败: {exc}")

    # Webhook (Feishu / WeCom / DingTalk / Discord / Generic)
    url = webhook_url.strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return (False, "请输入有效的 http/https Webhook 地址")

    lower_url = url.lower()
    if "feishu.cn" in lower_url or "larksuite.com" in lower_url:
        payload: dict[str, Any] = {"msg_type": "text", "content": {"text": text}}
    elif "qyapi.weixin.qq.com" in lower_url or "oapi.dingtalk.com" in lower_url:
        payload = {"msgtype": "text", "text": {"content": text}}
    elif "discord.com/api/webhooks" in lower_url or "discordapp.com/api/webhooks" in lower_url:
        payload = {"content": text}
    else:
        payload = {"text": text, "msg_type": "text", "content": {"text": text}}

    try:
        status, body = poster(url, payload)
        if 200 <= status < 300:
            return (True, "Webhook 推送成功")
        return (False, f"Webhook 返回 HTTP {status}: {body}")
    except Exception as exc:  # noqa: BLE001
        return (False, f"Webhook 发送失败: {exc}")
