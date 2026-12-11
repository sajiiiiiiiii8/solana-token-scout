import json
import os
import sys
import unittest
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import URLError
from urllib.request import Request, urlopen

from bot.app import main
from bot.health import BIND_HOST, HealthServer, listen_port, serve_health

ROOT = Path(__file__).resolve().parents[1]
SECRET = "super-secret-token-value"


class HealthServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = HealthServer("127.0.0.1", 0)
        self.server.start()
        self.base = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self) -> None:
        self.server.close()

    def _request(self, method: str, path: str) -> tuple[int, dict[str, str], bytes]:
        request = Request(self.base + path, method=method)
        with urlopen(request, timeout=2) as response:
            headers = {key.lower(): value for key, value in response.headers.items()}
            return response.status, headers, response.read()

    def test_get_health(self) -> None:
        status, headers, body = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["content-type"])
        self.assertEqual(json.loads(body), {"status": "ok"})

    def test_head_health(self) -> None:
        status, headers, body = self._request("HEAD", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertEqual(headers["content-length"], str(len(b'{"status":"ok"}\n')))

    def test_get_root(self) -> None:
        status, _headers, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})

    def test_head_root(self) -> None:
        status, _headers, body = self._request("HEAD", "/")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")

    def test_unknown_path_is_404(self) -> None:
        with self.assertRaises(URLError) as caught:
            self._request("GET", "/metrics")
        error = caught.exception
        self.assertEqual(getattr(error, "code", None), 404)
        self.assertNotIn(SECRET.encode(), error.read())

    def test_responses_omit_secrets_and_request_details(self) -> None:
        env = {"TELEGRAM_BOT_TOKEN": SECRET, "COINGECKO_API_KEY": SECRET, "PORT": "10000"}
        with patch.dict(os.environ, env, clear=False):
            status, headers, body = self._request("GET", f"/health?token={SECRET}")
        blob = body + "\n".join(f"{key}: {value}" for key, value in headers.items()).encode()
        self.assertEqual(status, 200)
        self.assertNotIn(SECRET.encode(), blob)
        self.assertNotIn(b"TELEGRAM_BOT_TOKEN", blob)
        self.assertNotIn(b"COINGECKO_API_KEY", blob)
        with self.assertRaises(URLError) as caught:
            self._request("GET", f"/{SECRET}")
        self.assertEqual(caught.exception.code, 404)
        self.assertNotIn(SECRET.encode(), caught.exception.read())

    def test_health_checks_are_not_access_logged(self) -> None:
        buffer = StringIO()
        previous = sys.stderr
        sys.stderr = buffer
        try:
            self._request("GET", "/health")
            self._request("HEAD", "/health")
            self._request("GET", "/")
            with self.assertRaises(URLError):
                self._request("GET", "/nope")
        finally:
            sys.stderr = previous
        logged = buffer.getvalue()
        self.assertNotIn('"GET', logged)
        self.assertNotIn('"HEAD', logged)
        self.assertNotIn("/health", logged)

    def test_close_stops_the_listener(self) -> None:
        self.server.close()
        self.server.close()
        with self.assertRaises(URLError):
            self._request("GET", "/health")


class ListenPortTests(unittest.TestCase):
    def test_unset_or_blank_binds_nothing(self) -> None:
        self.assertIsNone(listen_port({}))
        self.assertIsNone(listen_port({"PORT": ""}))
        self.assertIsNone(listen_port({"PORT": "   "}))

    def test_render_port(self) -> None:
        self.assertEqual(listen_port({"PORT": "10000"}), 10000)
        self.assertEqual(listen_port({"PORT": " 8080 "}), 8080)

    def test_invalid_port(self) -> None:
        for raw in ("nope", "0", "65536", "-1", "10000abc"):
            with self.assertRaises(ValueError):
                listen_port({"PORT": raw})

    def test_default_bind_host_is_all_interfaces(self) -> None:
        self.assertEqual(BIND_HOST, "0.0.0.0")
        server = serve_health(0, host=BIND_HOST)
        try:
            self.assertEqual(server.host, "0.0.0.0")
            self.assertGreater(server.port, 0)
            with urlopen(f"http://127.0.0.1:{server.port}/health", timeout=2) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.read()), {"status": "ok"})
        finally:
            server.close()


class MainWiringTests(unittest.TestCase):
    def test_unset_port_does_not_bind(self) -> None:
        env = {key: value for key, value in os.environ.items() if key != "PORT"}
        with patch.dict(os.environ, env, clear=True), \
             patch("bot.app.load_settings", return_value=_settings()), \
             patch("bot.app.serve_health") as serve, \
             patch("bot.app.build_application") as build:
            main()
        serve.assert_not_called()
        build.return_value.run_polling.assert_called_once_with(
            allowed_updates=["message", "callback_query"]
        )

    def test_port_starts_health_before_polling_and_closes(self) -> None:
        order: list[tuple[object, ...]] = []
        health = MagicMock()

        def _serve(port: int, host: str = BIND_HOST) -> MagicMock:
            order.append(("health", port, host))
            return health

        app = MagicMock()

        def _poll(allowed_updates: list[str] | None = None) -> None:
            order.append(("poll", allowed_updates))

        app.run_polling.side_effect = _poll
        env = {key: value for key, value in os.environ.items() if key != "PORT"}
        env["PORT"] = "10000"
        with patch.dict(os.environ, env, clear=True), \
             patch("bot.app.load_settings", return_value=_settings()), \
             patch("bot.app.serve_health", side_effect=_serve), \
             patch("bot.app.build_application", return_value=app):
            main()
        self.assertEqual(
            order,
            [("health", 10000, "0.0.0.0"), ("poll", ["message", "callback_query"])],
        )
        health.close.assert_called_once()

    def test_invalid_port_exits_before_polling(self) -> None:
        with patch.dict(os.environ, {"PORT": "nope"}, clear=True), \
             patch("bot.app.load_settings", return_value=_settings()), \
             patch("bot.app.serve_health") as serve, \
             patch("bot.app.build_application") as build:
            with self.assertRaises(SystemExit):
                main()
        serve.assert_not_called()
        build.assert_not_called()

    def test_missing_token_does_not_bind(self) -> None:
        with patch.dict(os.environ, {"PORT": "10000"}, clear=True), \
             patch("bot.app.load_settings", return_value=_settings(token=None)), \
             patch("bot.app.serve_health") as serve, \
             patch("bot.app.build_application") as build:
            with self.assertRaises(SystemExit):
                main()
        serve.assert_not_called()
        build.assert_not_called()

    def test_dockerfile_runs_the_module_unbuffered(self) -> None:
        text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn('CMD ["python", "-u", "-m", "bot"]', text)
        self.assertIn("COPY bot ./bot", text)


def _settings(token: str | None = "123:test") -> SimpleNamespace:
    return SimpleNamespace(telegram_token=token, bot_display_name="Solana Token Scout")
