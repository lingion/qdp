"""Web API 域异常必须回 JSON 错误信封, 且错误消息不得携带凭据。

审计发现: Client 构造/登录抛出的 AuthenticationError 等域异常不在
_handle_app_api 的 except (ValueError, RequestException) 覆盖范围内,
异常穿透 BaseHTTPRequestHandler 导致连接无响应直接断开
(RemoteDisconnected), 前端与 smoke 全部拿到网络错误而非结构化 API 错误。
同时 requests 异常字符串包含完整上游 URL(user/login 的 query 带
user_auth_token), 原样回给客户端/写日志会泄漏凭据。
"""
import io
import json
import unittest
from unittest.mock import patch

import requests

from qdp.exceptions import AuthenticationError, InvalidAppSecretError
from qdp.web import server


def _make_handler(path):
    handler = server._QDPWebHandler.__new__(server._QDPWebHandler)
    handler.path = path
    handler.headers = {"Accept": "application/json"}
    handler.rfile = io.BytesIO()
    handler.wfile = io.BytesIO()
    response = {"status": None, "headers": []}
    handler.send_response = lambda code: response.__setitem__("status", code)
    handler.send_header = lambda key, value: response["headers"].append((key, value))
    handler.end_headers = lambda: None
    handler._trace = lambda *args, **kwargs: None
    return handler, response


class DomainErrorEnvelopeTests(unittest.TestCase):
    def test_client_init_auth_error_returns_json_envelope(self):
        handler, response = _make_handler("/api/me")
        parsed = server.urllib.parse.urlparse(handler.path)
        with patch.object(server, "_get_client", side_effect=AuthenticationError("登录失败：Token 无效或过期")):
            server._QDPWebHandler._handle_app_api(handler, parsed)
        payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertEqual(response["status"], 401)
        self.assertEqual(payload["error"]["code"], "auth_failed")

    def test_search_auth_error_returns_json_envelope(self):
        handler, response = _make_handler("/api/search?q=x&type=tracks")
        parsed = server.urllib.parse.urlparse(handler.path)

        class _RaisingClient:
            def search(self, *args, **kwargs):
                raise AuthenticationError("登录失败：Token 无效或过期")

        with patch.object(server, "_get_client", return_value=_RaisingClient()):
            server._QDPWebHandler._handle_app_api(handler, parsed)
        payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertEqual(response["status"], 401)

    def test_track_url_secret_error_returns_json_envelope(self):
        handler, response = _make_handler("/api/track-url?id=42&fmt=5")
        parsed = server.urllib.parse.urlparse(handler.path)

        class _RaisingClient:
            def get_track_url(self, *args, **kwargs):
                raise InvalidAppSecretError("API 签名错误 (App Secret 可能已失效)")

        with patch.object(server, "_get_client", return_value=_RaisingClient()):
            server._QDPWebHandler._handle_app_api(handler, parsed)
        payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertGreaterEqual(response["status"], 400)


class ErrorMessageRedactionTests(unittest.TestCase):
    def test_api_error_message_redacts_token_in_url(self):
        handler, response = _make_handler("/api/me")
        leaky = (
            "HTTPSConnectionPool(host='www.qobuz.com', port=443): Read timed out. "
            "(url: https://www.qobuz.com/api.json/0.2/user/login?user_id=123&user_auth_token=SUPERSECRETTOKEN&password=hunter2)"
        )
        handler._send_api_error(500, "me_lookup_failed", leaky)
        body = handler.wfile.getvalue().decode("utf-8")
        self.assertNotIn("SUPERSECRETTOKEN", body)
        self.assertNotIn("hunter2", body)
        payload = json.loads(body)
        self.assertFalse(payload["ok"])

    def test_redact_secrets_keeps_non_secret_text(self):
        text = "user_id=123&user_auth_token=abcDEF012&format_id=5"
        redacted = server._redact_secrets(text)
        self.assertIn("user_id=123", redacted)
        self.assertIn("format_id=5", redacted)
        self.assertNotIn("abcDEF012", redacted)


class MeProbeParamsTests(unittest.TestCase):
    def test_me_probe_uses_real_user_id_and_token(self):
        handler, response = _make_handler("/api/me")
        parsed = server.urllib.parse.urlparse(handler.path)
        captured = {}

        class _FakeClient:
            uat = "real-token-42"
            label = "Studio"
            session = type("S", (), {"headers": {"X-User-Auth-Token": "real-token-42"}})()

            def api_call(self, epoint, **kwargs):
                captured.update(kwargs)
                return {"user": {"id": 7, "display_name": "tester", "subscription": {}}}

        with patch.object(server, "_get_client", return_value=_FakeClient()), patch.object(
            server, "_get_runtime_defaults", return_value={"user_id": "7", "user_auth_token": "real-token-42"}
        ), patch.object(server, "get_active_account", return_value="acc"):
            server._QDPWebHandler._handle_app_api(handler, parsed)
        payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(captured.get("user_id"), "7")
        self.assertEqual(captured.get("user_auth_token"), "real-token-42")


if __name__ == "__main__":
    unittest.main()

class InvalidQualityEnvelopeTests(unittest.TestCase):
    def test_track_url_invalid_fmt_returns_400_envelope(self):
        from qdp.exceptions import InvalidQuality
        handler, response = _make_handler("/api/track-url?id=42&fmt=8")
        parsed = server.urllib.parse.urlparse(handler.path)

        class _RaisingClient:
            def get_track_url(self, *args, **kwargs):
                raise InvalidQuality("画质 ID 无效")

        with patch.object(server, "_get_client", return_value=_RaisingClient()):
            server._QDPWebHandler._handle_app_api(handler, parsed)
        payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertEqual(response["status"], 400)
        self.assertEqual(payload["error"]["code"], "invalid_quality")
