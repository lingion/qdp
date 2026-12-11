"""下载完整性与外层重试边界的回归锁。

审计发现两个真实失败路径:
1. _download_and_tag 只在上游带 Content-Length 时校验大小; 代理返回
   chunked(无 Content-Length)时, 截断/损坏的响应体直接被 rename 成最终
   .flac/.mp3, 用户拿到坏文件且统计记成功。
2. _run_multithreaded_download 外层重试把 copyright/auth/http 这类永久
   失败也整批重跑 max_retries+1 次, 每次注定失败(试听曲目被重复请求 5 轮)。
"""
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

import requests

from qdp.downloader import Download, DownloadPipelineError


class _FakeResponse:
    def __init__(self, content, headers=None, status_code=200):
        self.content = content
        self.headers = headers or {}
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code} error")

    def iter_content(self, chunk_size=32768):
        for idx in range(0, len(self.content), chunk_size):
            yield self.content[idx:idx + chunk_size]


class _ProgressStub:
    def update(self, *args, **kwargs):
        pass

    def start_task(self, *args, **kwargs):
        pass

    def advance(self, *args, **kwargs):
        pass

    def add_task(self, *args, **kwargs):
        return 1

    def remove_task(self, *args, **kwargs):
        pass


def _make_downloader(tmp, **kwargs):
    client = type("Client", (), {})()
    defaults = dict(max_retries=0, workers=2)
    defaults.update(kwargs)
    return Download(client, "t1", tmp, 6, **defaults)


class DownloadIntegrityTests(unittest.TestCase):
    def test_corrupt_body_without_content_length_is_not_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = _make_downloader(tmp)
            track = {"id": "t1", "title": "Song", "track_number": 1}
            album = {"artist": {"name": "A"}, "title": "Album", "release_date_original": "2024-01-01"}
            fake = _FakeResponse(b"this is not audio data at all", headers={})
            with patch("qdp.downloader.requests.get", return_value=fake):
                with self.assertRaises(DownloadPipelineError):
                    d._download_and_tag(
                        tmp, 1, {"url": "https://cdn.example.com/f.flac"}, track, album,
                        False, False, None, _ProgressStub(), 1, ind_cover=False,
                        track_fmt="{tracknumber}. {tracktitle}",
                    )
            leftovers = [n for n in os.listdir(tmp) if n.endswith((".flac", ".mp3"))]
            self.assertEqual(leftovers, [], "损坏响应体不得被保留为最终音频文件")

    def test_valid_flac_body_is_kept(self):
        from tests.test_library_tools import _make_min_flac
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src.flac")
            _make_min_flac(src)
            with open(src, "rb") as fp:
                body = fp.read()
            os.remove(src)
            d = _make_downloader(tmp)
            track = {"id": "t1", "title": "Song", "track_number": 1}
            album = {"artist": {"name": "A"}, "title": "Album", "release_date_original": "2024-01-01"}
            fake = _FakeResponse(body, headers={})
            with patch("qdp.downloader.requests.get", return_value=fake):
                d._download_and_tag(
                    tmp, 1, {"url": "https://cdn.example.com/f.flac"}, track, album,
                    False, False, None, _ProgressStub(), 1, ind_cover=False,
                    track_fmt="{tracknumber}. {tracktitle}",
                )
            self.assertEqual(track.get("_download_status"), "downloaded")
            finals = [n for n in os.listdir(tmp) if n.endswith(".flac")]
            self.assertEqual(len(finals), 1)


class OuterRetryBoundaryTests(unittest.TestCase):
    def test_permanent_failures_not_requeued(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = _make_downloader(tmp, max_retries=3)
            calls = []
            lock = threading.Lock()

            def fake_process(item, count, total, meta, dirn, is_multiple, progress, overall_task_id, failed_list, ind_cover, track_fmt):
                with lock:
                    calls.append(str(item.get("id")))
                category = "copyright" if item.get("id") == "bad" else "network"
                if item.get("id") == "bad" or len([c for c in calls if c == "net"]) < 2:
                    failed_list.append({"item": item, "error": "x", "category": category, "album": "A", "path": tmp, "label": "L"})

            items = [{"id": "bad", "title": "sample only"}, {"id": "net", "title": "flaky"}]
            with patch.object(d, "_process_single_track", side_effect=fake_process), patch("qdp.downloader.time.sleep"):
                stats = d._run_multithreaded_download(items, tmp, None, False, False, "{tracktitle}")
            self.assertEqual(calls.count("bad"), 1, "copyright 永久失败不得整批重跑")
            self.assertEqual(stats["invalid"], 1)
            self.assertEqual(stats["success"], 1, "network 失败重试后成功应计成功")


if __name__ == "__main__":
    unittest.main()

class SkippedStatsTests(unittest.TestCase):
    def test_existing_valid_file_counted_as_skipped_not_success(self):
        from tests.test_library_tools import _make_min_flac
        with tempfile.TemporaryDirectory() as tmp:
            d = _make_downloader(tmp)
            _make_min_flac(os.path.join(tmp, "Song.flac"))
            track = {"id": "t1", "title": "Song", "track_number": 1, "media_number": 1}
            resolved = {
                "payload": {"url": "https://cdn.example.com/t1.flac", "bit_depth": 16, "sampling_rate": 44.1},
                "actual_quality": {"quality_code": 6},
                "requested_quality": 6,
                "source_quality": {},
                "reason": None,
            }
            with patch.object(d, "_resolve_track_url_with_fallback", return_value=resolved):
                stats = d._run_multithreaded_download([track], tmp, None, False, False, "{tracktitle}")
            self.assertEqual(stats["skipped"], 1, "已存在且校验通过的文件应计跳过")
            self.assertEqual(stats["success"], 0, "跳过不得计入新下载成功")

    def test_skipped_count_survives_retry_rounds(self):
        """第 1 轮 skipped + 第 2 轮重试成功: skipped 统计不得被后轮覆盖归零。

        复核发现: stats['skipped'] 每轮用当轮 queue_items 重算并直接赋值,
        第 2 轮 queue_items 只含瞬时失败重试项, 早轮 skipped 计数被清零。
        """
        with tempfile.TemporaryDirectory() as tmp:
            d = _make_downloader(tmp, max_retries=2)
            calls = []
            lock = threading.Lock()

            def fake_process(item, count, total, meta, dirn, is_multiple, progress, overall_task_id, failed_list, ind_cover, track_fmt):
                tid = item["id"]
                with lock:
                    calls.append(tid)
                if tid == "skip":
                    item["_download_status"] = "skipped"
                    return
                if calls.count("net") < 2:
                    failed_list.append({"item": item, "error": "x", "category": "network", "album": "A", "path": tmp, "label": "L"})
                else:
                    item["_download_status"] = "downloaded"

            items = [{"id": "skip", "title": "A"}, {"id": "net", "title": "B"}]
            with patch.object(d, "_process_single_track", side_effect=fake_process), patch("qdp.downloader.time.sleep"):
                stats = d._run_multithreaded_download(items, tmp, None, False, False, "{tracktitle}")
            self.assertEqual(stats["skipped"], 1, "早轮 skipped 不得被重试轮覆盖归零")
            self.assertEqual(stats["success"], 1)
            self.assertEqual(stats["failed"], 0)
