"""web /api/download-tagged 下载完整性与并发边界回归锁。

审计发现:
1. 单曲/专辑/歌单下载直接 open(save_path, "wb") 写最终路径, 连接中断或
   截断时半截文件永久留在用户目录, 且无 Content-Length 校验。
2. workers 参数被解析后从未使用, 专辑/歌单永远串行。
"""
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

import requests

from qdp.web import server


class _FakeStreamResponse:
    def __init__(self, content, headers=None, status_code=200, truncate=False):
        self.content = content
        self.headers = headers or {}
        self.status_code = status_code
        self._truncate = truncate

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code} error")

    def iter_content(self, chunk_size=8192):
        data = self.content
        if self._truncate:
            data = data[: len(data) // 2]
        for idx in range(0, len(data), chunk_size):
            yield data[idx:idx + chunk_size]


class StreamToFileTests(unittest.TestCase):
    def test_success_writes_final_file_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            save = os.path.join(tmp, "song.flac")
            fake = _FakeStreamResponse(b"audio-bytes" * 100, headers={"Content-Length": str(11 * 100)})
            with patch.object(server.requests, "get", return_value=fake):
                server._fetch_stream_to_file("http://127.0.0.1:1/stream?url=x", save)
            with open(save, "rb") as fp:
                self.assertEqual(fp.read(), b"audio-bytes" * 100)
            self.assertFalse(os.path.exists(save + ".part"))

    def test_truncated_body_leaves_no_final_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            save = os.path.join(tmp, "song.flac")
            fake = _FakeStreamResponse(b"audio-bytes" * 100, headers={"Content-Length": str(11 * 100)}, truncate=True)
            with patch.object(server.requests, "get", return_value=fake):
                with self.assertRaises((OSError, requests.exceptions.RequestException)):
                    server._fetch_stream_to_file("http://127.0.0.1:1/stream?url=x", save)
            self.assertFalse(os.path.exists(save), "截断下载不得留下最终文件")
            self.assertFalse(os.path.exists(save + ".part"), "临时文件必须清理")

    def test_mid_stream_error_leaves_no_final_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            save = os.path.join(tmp, "song.flac")

            class _Boom(_FakeStreamResponse):
                def iter_content(self, chunk_size=8192):
                    yield b"partial"
                    raise requests.exceptions.ChunkedEncodingError("connection broken")

            with patch.object(server.requests, "get", return_value=_Boom(b"x" * 100)):
                with self.assertRaises(requests.exceptions.RequestException):
                    server._fetch_stream_to_file("http://127.0.0.1:1/stream?url=x", save)
            self.assertFalse(os.path.exists(save))
            self.assertFalse(os.path.exists(save + ".part"))


class _FakeClient:
    def __init__(self, fail_ids=()):
        self.fail_ids = set(fail_ids)

    def get_track_url(self, tid, fmt):
        if str(tid) in self.fail_ids:
            raise ValueError("no url")
        return {"url": f"https://cdn.example.com/{tid}.flac"}

    def get_track_meta(self, tid):
        return {"title": f"Song {tid}", "performer": {"name": "A"}, "maximum_bit_depth": 16, "maximum_sampling_rate": 44.1}


class ConcurrentTrackDownloadTests(unittest.TestCase):
    def test_all_tracks_downloaded_with_index_names_and_failures_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient(fail_ids={"2"})
            fake = _FakeStreamResponse(b"audio" * 50, headers={"Content-Length": str(5 * 50)})
            with patch.object(server.requests, "get", return_value=fake):
                result = server._download_tracks_concurrent(
                    client, "http://127.0.0.1:1", ["1", "2", "3"], tmp, 6, workers=3,
                )
            names = sorted(os.listdir(tmp))
            self.assertEqual(len(names), 2, "失败曲目不阻塞其余曲目")
            self.assertTrue(names[0].startswith("01 - "))
            self.assertTrue(names[1].startswith("03 - "), "序号按原始列表位置保留")
            self.assertEqual(result["failed"], ["2"])
            self.assertEqual(result["downloaded"], 2)

    def test_workers_clamped_to_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient()
            fake = _FakeStreamResponse(b"audio" * 50, headers={"Content-Length": str(5 * 50)})
            observed = []
            real_executor = server.ThreadPoolExecutor

            def spy_executor(*args, **kwargs):
                observed.append(kwargs.get("max_workers"))
                return real_executor(*args, **kwargs)

            with patch.object(server.requests, "get", return_value=fake), patch.object(server, "ThreadPoolExecutor", side_effect=spy_executor):
                server._download_tracks_concurrent(client, "http://127.0.0.1:1", ["1", "2"], tmp, 6, workers=999)
                server._download_tracks_concurrent(client, "http://127.0.0.1:1", ["1", "2"], tmp, 6, workers=0)
            self.assertTrue(all(1 <= w <= server._MAX_DOWNLOAD_WORKERS for w in observed), f"workers 越界: {observed}")


if __name__ == "__main__":
    unittest.main()