"""币安归档客户端的重试语义（不联网）。

下载阶段实测过一个坑：Python 3.9 里 ``socket.timeout`` 与 ``TimeoutError`` 是两个类，
``_open`` 当初只列了后面那个，于是「一次读超时」直接把整批下载打断。这两条用例把这个
行为钉住，免得以后有人把 except 列表改窄。
"""

import socket
import unittest
from unittest import mock

from projects.single_coin_ta.clients import binance
from projects.single_coin_ta.clients.binance import VisionKlineClient


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Opener:
    """按剧本逐次抛出/返回：列表里是 Exception 就抛，是 bytes 就当成响应体。"""

    def __init__(self, outcomes):
        self._outcomes = list(outcomes)
        self.calls = 0

    def open(self, request, timeout=None):
        self.calls += 1
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return _Response(outcome)


class OpenRetryTest(unittest.TestCase):
    def _run(self, outcomes, retries=3):
        client = VisionKlineClient(max_retries=retries, workers=1)
        opener = _Opener(outcomes)
        with mock.patch.object(binance.urllib.request, "build_opener", return_value=opener):
            with mock.patch.object(binance.time, "sleep", return_value=None):
                return client, opener, client._open("https://example.invalid/x.zip")

    def test_transient_socket_timeout_is_retried_then_succeeds(self):
        _client, opener, raw = self._run([socket.timeout("read timed out"), b"ok"])

        self.assertEqual(raw, b"ok")
        self.assertEqual(opener.calls, 2)

    def test_exhausted_retries_raise_runtime_error(self):
        client = VisionKlineClient(max_retries=3, workers=1)
        opener = _Opener([socket.timeout("a"), socket.timeout("b"), socket.timeout("c")])

        with mock.patch.object(binance.urllib.request, "build_opener", return_value=opener):
            with mock.patch.object(binance.time, "sleep", return_value=None):
                with self.assertRaises(RuntimeError):
                    client._open("https://example.invalid/x.zip")

        self.assertEqual(opener.calls, 3)


if __name__ == "__main__":
    unittest.main()
