"""下载失败消息的凭据脱敏回归锁。

审计发现: requests 异常字符串携带完整上游 URL(getFileUrl 的 query 含
request_sig, user/login 含 user_auth_token/password)。downloader 把
str(exc) 原样写进 failed_list、console.print 失败行与 logger.warning,
凭据随终端输出/日志落盘。
"""
import unittest
from unittest.mock import patch

import requests

from qdp.downloader import Download
from qdp.utils import redact_secrets


LEAKY = (
    "HTTPSConnectionPool(host='www.qobuz.com', port=443): Max retries exceeded "
    "(url: /api.json/0.2/track/getFileUrl?request_ts=1&request_sig=SECRETSIG123&track_id=9&format_id=27"
    "&user_auth_token=SECRETTOKEN456&password=hunter2)"
)


class RedactSecretsUtilTests(unittest.TestCase):
    def test_redacts_all_secret_fields(self):
        out = redact_secrets(LEAKY)
        self.assertNotIn("SECRETSIG123", out)
        self.assertNotIn("SECRETTOKEN456", out)
        self.assertNotIn("hunter2", out)
        self.assertIn("track_id=9", out)
        self.assertIn("format_id=27", out)

    def test_empty_and_plain_text_passthrough(self):
        self.assertEqual(redact_secrets(""), "")
        self.assertEqual(redact_secrets("plain error"), "plain error")


class FailedListRedactionTests(unittest.TestCase):
    def test_process_single_track_failure_message_redacted(self):
        client = type("Client", (), {})()
        d = Download(client, "t1", "/tmp/qdp-redact-test", 27)
        item = {"id": "t1", "title": "Song", "album": {"title": "A"}}
        failed_list = []

        class _Progress:
            console = type("C", (), {"print": staticmethod(lambda *a, **k: None)})()

            def update(self, *a, **k):
                pass

            def add_task(self, *a, **k):
                return 1

            def remove_task(self, *a, **k):
                pass

        with patch.object(d, "_process_real_track", side_effect=requests.exceptions.ConnectionError(LEAKY)):
            d._process_single_track(item, 1, 1, {"title": "A"}, "/tmp", False, _Progress(), 0, failed_list, False, "{tracktitle}")
        self.assertEqual(len(failed_list), 1)
        self.assertNotIn("SECRETTOKEN456", failed_list[0]["error"])
        self.assertNotIn("SECRETSIG123", failed_list[0]["error"])
        self.assertNotIn("hunter2", failed_list[0]["error"])


if __name__ == "__main__":
    unittest.main()