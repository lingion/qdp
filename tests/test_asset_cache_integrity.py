"""辅助资产与音频缓存的完整性回归锁。

审计发现:
1. _get_extra_proxy 直接 open(extra_file, 'wb') 写最终路径, 响应截断/
   异常时半截 cover.jpg 留在专辑目录; 下次运行 os.path.isfile 命中即跳过,
   坏封面被永久缓存。
2. 音频缓存两条写入路径(_prime_audio_cache worker 与 /stream 边播边存)
   都不比对 Content-Length, 截断的 .part 被 os.replace 成正式缓存后
   永久回放坏音频。
"""
import os
import tempfile
import unittest
from unittest.mock import patch

import requests

from qdp import downloader
from qdp.web import server


class _FakeResponse:
    def __init__(self, content, headers=None, status_code=200, truncate=False):
        self.content = content
        self.headers = headers or {}
        self.status_code = status_code
        self._truncate = truncate

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code} error")

    def iter_content(self, chunk_size=65536):
        data = self.content
        if self._truncate:
            data = data[: len(data) // 2]
        for idx in range(0, len(data), chunk_size):
            yield data[idx:idx + chunk_size]


class ExtraAssetAtomicWriteTests(unittest.TestCase):
    def test_interrupted_cover_write_not_left_behind(self):
        with tempfile.TemporaryDirectory() as tmp:
            class _BoomResponse(_FakeResponse):
                @property
                def content(self):
                    raise requests.exceptions.ConnectionError("connection dropped mid-body")

                @content.setter
                def content(self, value):
                    self._content = value

            fake = _BoomResponse(b"x" * 100, headers={})
            with patch.object(downloader.requests, "get", return_value=fake):
                downloader._get_extra_proxy("https://cdn.example.com/cover.jpg", tmp, "cover.jpg")
            self.assertFalse(os.path.exists(os.path.join(tmp, "cover.jpg")), "中断下载不得留在最终路径")
            leftovers = [n for n in os.listdir(tmp) if n.endswith(".tmp") or n.endswith(".part")]
            self.assertEqual(leftovers, [], "临时文件必须清理")

    def test_complete_cover_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            body = b"\xff\xd8" + b"x" * 1000
            fake = _FakeResponse(body, headers={"Content-Length": str(len(body))})
            with patch.object(downloader.requests, "get", return_value=fake):
                downloader._get_extra_proxy("https://cdn.example.com/cover.jpg", tmp, "cover.jpg")
            with open(os.path.join(tmp, "cover.jpg"), "rb") as fp:
                self.assertEqual(fp.read(), body)


class PrimeAudioCacheIntegrityTests(unittest.TestCase):
    def test_truncated_prime_does_not_publish_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = os.path.join(tmp, "42_6.flac")
            fake = _FakeResponse(b"audio" * 1000, headers={"Content-Length": "5000"}, truncate=True)
            with patch.object(server, "_audio_cache_file", return_value=cache_file), patch.object(
                server.requests, "get", return_value=fake
            ), patch.object(server, "_get_user_agent", return_value="test-agent"):
                server._prime_audio_cache("42", 6, "https://cdn.example.com/42.flac")
                # worker 是 daemon 线程, 等它结束
                import time
                deadline = time.time() + 5
                while time.time() < deadline:
                    with server._AUDIO_CACHE_INFLIGHT_LOCK:
                        busy = cache_file in server._AUDIO_CACHE_INFLIGHT
                    if not busy:
                        break
                    time.sleep(0.05)
            self.assertFalse(os.path.exists(cache_file), "截断的预热缓存不得发布为正式缓存")
            self.assertFalse(os.path.exists(cache_file + ".part"), ".part 必须清理")

    def test_complete_prime_publishes_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = os.path.join(tmp, "42_6.flac")
            body = b"audio" * 1000
            fake = _FakeResponse(body, headers={"Content-Length": str(len(body))})
            with patch.object(server, "_audio_cache_file", return_value=cache_file), patch.object(
                server.requests, "get", return_value=fake
            ), patch.object(server, "_get_user_agent", return_value="test-agent"):
                server._prime_audio_cache("42", 6, "https://cdn.example.com/42.flac")
                import time
                deadline = time.time() + 5
                while time.time() < deadline and not os.path.exists(cache_file):
                    time.sleep(0.05)
            self.assertTrue(os.path.exists(cache_file))
            with open(cache_file, "rb") as fp:
                self.assertEqual(fp.read(), body)


if __name__ == "__main__":
    unittest.main()