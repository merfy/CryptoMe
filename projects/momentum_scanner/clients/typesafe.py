"""TypeSafe System One（Jev）客户端：把自然语言状态换成带概率的判断。

它**不是**行情源，也不预测价格。Jev 回答的是语义问题——「这波看起来是不是
垂直拉升的尾部」「这像不像低质量的炒作泵」——代码再拿这些判断去分组统计，
自己算胜率。详见 docs 36。

接口是 POST + JSON body（`state` / `model` / `questions`）。key 只走
`Authorization` 请求头，和 CoinGecko 一样的理由：绝不写进仓库，从环境变量读。
"""

from __future__ import annotations

from typing import Any, Mapping

from projects.momentum_scanner.clients.http import Fetcher, post_json
from projects.momentum_scanner.config import settings


class TypeSafeError(RuntimeError):
    """请求活着但返回的形状不对——和网络错误区分开，好让上层决定要不要重试。"""


class TypeSafeClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = settings.TYPESAFE_BASE_URL,
        model: str = settings.TYPESAFE_MODEL,
        proxy: str | None = None,
        timeout: float = settings.TYPESAFE_TIMEOUT_SECONDS,
        post: Fetcher | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.proxy = proxy
        self.timeout = timeout
        self._post = post

    def _send(self, payload: Mapping[str, Any]) -> Any:
        if self._post is not None:
            return self._post(self.base_url, payload, self.timeout, self.proxy)
        return post_json(
            self.base_url,
            payload,
            timeout=self.timeout,
            proxy=self.proxy,
            headers={"Authorization": f"Bearer {self.api_key}"},
        )

    def evaluate(self, state: Any, questions: Mapping[str, Any]) -> dict[str, Any]:
        """跑一次判别，返回整个响应（``answers`` 按 question id 索引）。"""
        if not self.api_key and self._post is None:
            raise TypeSafeError(
                "没有 TypeSafe API key：把 TYPESAFE_API_KEY 设进环境变量"
                "（仓库里不存 key，见 docs 36）"
            )
        response = self._send(
            {"state": state, "model": self.model, "questions": dict(questions)}
        )
        if not isinstance(response, dict) or "answers" not in response:
            raise TypeSafeError(f"返回里没有 answers：{str(response)[:200]}")
        return response
