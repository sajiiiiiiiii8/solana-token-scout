"""HTTP health check for hosts that require a bound port.

Render Free Web Services set PORT and expect the process to listen on
0.0.0.0:$PORT. Local runs leave PORT unset and do not open a socket.
The response is a fixed status document and never includes environment
variables, tokens, or other secrets.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

log = logging.getLogger("bot.health")

BIND_HOST = "0.0.0.0"
_OK_BODY = b'{"status":"ok"}\n'
_NOT_FOUND_BODY = b'{"status":"not_found"}\n'
_HEALTH_PATHS = frozenset({"/", "/health"})


class _QuietHandler(BaseHTTPRequestHandler):
    """GET and HEAD for / and /health. Every other path is 404.

    Access lines are suppressed. Health checks would otherwise write a
    line to stderr on every probe.
    """

    protocol_version = "HTTP/1.1"
    server_version = "health"
    sys_version = ""

    def do_GET(self) -> None:
        self._reply(include_body=True)

    def do_HEAD(self) -> None:
        self._reply(include_body=False)

    def _reply(self, include_body: bool) -> None:
        path = urlsplit(self.path).path or "/"
        if path in _HEALTH_PATHS:
            status = 200
            body = _OK_BODY
        else:
            status = 404
            body = _NOT_FOUND_BODY
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        if include_body:
            self.wfile.write(body)
        self.close_connection = True

    def log_message(self, format: str, *args: object) -> None:
        return


class _Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class HealthServer:
    """ThreadingHTTPServer running in a daemon thread."""

    def __init__(self, host: str, port: int) -> None:
        self._httpd = _Server((host, port), _QuietHandler)
        self.host = host
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="health-http",
            daemon=True,
        )
        self._closed = False

    def start(self) -> None:
        self._thread.start()
        if not self._wait_until_ready():
            self.close()
            raise RuntimeError(f"health server failed to listen on {self.host}:{self.port}")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        # shutdown() must run from this thread, not the serve_forever thread.
        # Skip it when the thread never entered the loop, or it would wait
        # forever on an event serve_forever sets as it exits.
        if self._thread.is_alive():
            try:
                self._httpd.shutdown()
            except Exception:
                log.debug("health server shutdown raised", exc_info=True)
        try:
            self._httpd.server_close()
        except Exception:
            log.debug("health server close raised", exc_info=True)
        if self._thread.is_alive():
            self._thread.join(timeout=5)

    def _wait_until_ready(self) -> bool:
        """Block until serve_forever is accepting connections.

        A successful request also means HTTPServer.shutdown() will not
        deadlock waiting for a loop that has not started.
        """
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if not self._thread.is_alive():
                return False
            try:
                address = (self._client_host(), self.port)
                with socket.create_connection(address, timeout=0.2) as sock:
                    sock.sendall(
                        b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
                    )
                    data = sock.recv(128)
                if b" 200 " in data:
                    return True
            except OSError:
                time.sleep(0.02)
        return False

    def _client_host(self) -> str:
        bound = self._httpd.server_address[0]
        if bound in {"0.0.0.0", "::", ""}:
            return "127.0.0.1"
        return bound


def listen_port(environ: Mapping[str, str] | None = None) -> int | None:
    """Return the port to bind, or None when PORT is unset or blank."""
    source = os.environ if environ is None else environ
    raw = source.get("PORT")
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if not text.isdigit():
        raise ValueError("PORT must be an integer between 1 and 65535")
    port = int(text)
    if port < 1 or port > 65535:
        raise ValueError("PORT must be an integer between 1 and 65535")
    return port


def serve_health(port: int, host: str = BIND_HOST) -> HealthServer:
    """Bind host:port and serve health checks until HealthServer.close()."""
    try:
        server = HealthServer(host, port)
    except OSError as exc:
        raise RuntimeError(f"could not bind health check on {host}:{port}") from exc
    try:
        server.start()
    except Exception:
        server.close()
        raise
    log.info("health check listening on %s:%s", host, port)
    return server
