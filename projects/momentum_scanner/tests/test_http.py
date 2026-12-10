"""重试逻辑的离线测试：不碰网络，用假的 opener。"""

import gzip
import http.client
import json
import unittest
from unittest import mock

from projects.momentum_scanner.clients import http as http_client


class FakeResponse:
    def __init__(self, payload, content_encoding=None):
        body = json.dumps(payload).encode("utf-8")
        if content_encoding is not None:
            body = gzip.compress(body)
        self._payload = body
        self.headers = {"Content-Encoding": content_encoding} if content_encoding else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self):
        return self._payload


class FakeOpener:
    """前 `failures` 次抛指定异常，之后返回正常响应。"""

    def __init__(self, failures, error, content_encoding=None):
        self.failures = failures
        self.error = error
        self.calls = 0
        self.content_encoding = content_encoding
        self.requests = []

    def open(self, request, timeout=None):
        self.calls += 1
        self.requests.append(request)
        if self.calls <= self.failures:
            raise self.error
        return FakeResponse({"ok": True}, content_encoding=self.content_encoding)


def call_with(opener, **kwargs):
    with mock.patch("urllib.request.build_opener", return_value=opener), mock.patch(
        "time.sleep"
    ):
        return http_client.get_json("https://example.invalid/api", **kwargs)


def post_with(opener, **kwargs):
    with mock.patch("urllib.request.build_opener", return_value=opener), mock.patch(
        "time.sleep"
    ):
        return http_client.post_json("https://example.invalid/api", {"a": 1}, **kwargs)


class RetryTest(unittest.TestCase):
    def test_truncated_response_is_retried(self):
        """代理把响应截断（IncompleteRead）时不能直接放弃整轮扫描。"""
        opener = FakeOpener(1, http.client.IncompleteRead(b"x", 100))

        self.assertEqual(call_with(opener), {"ok": True})
        self.assertEqual(opener.calls, 2)

    def test_reset_connection_is_retried(self):
        opener = FakeOpener(2, ConnectionResetError("connection reset"))

        self.assertEqual(call_with(opener), {"ok": True})
        self.assertEqual(opener.calls, 3)

    def test_retries_are_bounded(self):
        opener = FakeOpener(99, http.client.IncompleteRead(b"x", 100))

        with self.assertRaises(RuntimeError):
            call_with(opener)
        self.assertEqual(opener.calls, 4)


class GzipTest(unittest.TestCase):
    """2026-10-09：`/api/v3/exchangeInfo` 不带 Accept-Encoding 时是 17.7 MB。

    实测（走本地代理）30 秒只下到 1.5 MB，整轮扫描光这一个响应就超过 600 秒超时；
    同一个响应带上 gzip 之后是 324 KB / 1.6 秒。所以「要 gzip」和「按 Content-Encoding
    解压」都得守住，缺一个就把整轮扫描拖垮。
    """

    def test_response_is_asked_for_gzip(self):
        opener = FakeOpener(0, None)

        call_with(opener)

        self.assertEqual(opener.requests[0].get_header("Accept-encoding"), "gzip")

    def test_gzip_response_is_decompressed(self):
        opener = FakeOpener(0, None, content_encoding="gzip")

        self.assertEqual(call_with(opener), {"ok": True})
        self.assertEqual(opener.calls, 1)

    def test_plain_response_still_parses(self):
        """服务端不压缩时必须照常工作——不能因为加了头就假定响应一定是 gzip。"""
        opener = FakeOpener(0, None, content_encoding=None)

        self.assertEqual(call_with(opener), {"ok": True})


class ExtraHeaderTest(unittest.TestCase):
    """2026-10-09：CoinGecko 的 Demo key 只能走请求头。

    同一个 key 放进 query（`?x_cg_demo_api_key=`）会被判 `10002 API Key Missing`
    直接 401，所以「能带自定义头」是客户端能不能挂上 key 的前提。
    """

    def test_extra_headers_are_sent(self):
        opener = FakeOpener(0, None)

        call_with(opener, headers={"x-cg-demo-api-key": "CG-test"})

        self.assertEqual(opener.requests[0].get_header("X-cg-demo-api-key"), "CG-test")

    def test_extra_headers_do_not_drop_defaults(self):
        opener = FakeOpener(0, None)

        call_with(opener, headers={"x-cg-demo-api-key": "CG-test"})

        self.assertEqual(opener.requests[0].get_header("Accept"), "application/json")
        self.assertEqual(opener.requests[0].get_header("Accept-encoding"), "gzip")


if __name__ == "__main__":
    unittest.main()


class PostJsonTest(unittest.TestCase):
    """TypeSafe 的判别接口是 POST + JSON body，所以 HTTP 层要能发 POST。

    实现上是把重试循环抽出来给 GET/POST 共用（2026-10-10）。这里守住三件事：
    方法真的是 POST、body 是 JSON、以及 POST 也走同一套重试与自定义头。
    """

    def test_method_and_body(self):
        opener = FakeOpener(0, None)

        self.assertEqual(post_with(opener), {"ok": True})
        request = opener.requests[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data.decode("utf-8")), {"a": 1})
        self.assertEqual(request.get_header("Content-type"), "application/json")

    def test_post_retries_like_get(self):
        opener = FakeOpener(1, ConnectionResetError("reset"))

        self.assertEqual(post_with(opener), {"ok": True})
        self.assertEqual(opener.calls, 2)

    def test_post_keeps_extra_headers(self):
        opener = FakeOpener(0, None)

        post_with(opener, headers={"Authorization": "Bearer k"})

        self.assertEqual(opener.requests[0].get_header("Authorization"), "Bearer k")
        self.assertEqual(opener.requests[0].get_header("Accept-encoding"), "gzip")


if __name__ == "__main__":
    unittest.main()
