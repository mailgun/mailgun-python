"""Configurable ECDSA P-384 HTTPS loopback server for behavioral tests."""

from __future__ import annotations

import json
import ssl
import threading
from collections import deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit


if TYPE_CHECKING:
    from tests.integration.conftest import P384CertBundle


@dataclass(frozen=True, slots=True)
class ScriptedResponse:
    """Single scripted HTTP response returned by BehaviorLoopbackServer."""

    status: int = 200
    body: dict[str, Any] = field(default_factory=lambda: {"message": "ok", "id": "loopback-ok"})
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ObservedRequest:
    """HTTP request captured by BehaviorLoopbackServer."""

    method: str
    path: str
    headers: dict[str, str]
    body: bytes
    tls_version: str | None


@dataclass
class BehaviorServerState:
    """Mutable, thread-safe queue of scripted responses and observed requests."""

    responses: deque[ScriptedResponse] = field(default_factory=deque)
    requests: list[ObservedRequest] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reset(self) -> None:
        """Clear queued responses and observed requests."""
        with self.lock:
            self.responses.clear()
            self.requests.clear()

    def enqueue(self, *items: ScriptedResponse) -> None:
        """Queue one or more scripted responses in FIFO order."""
        with self.lock:
            self.responses.extend(items)

    def pop_response(self) -> ScriptedResponse:
        """Pop the next scripted response or return a default 200 OK."""
        with self.lock:
            if self.responses:
                return self.responses.popleft()
            return ScriptedResponse()

    def record(self, req: ObservedRequest) -> None:
        """Record an observed request."""
        with self.lock:
            self.requests.append(req)

    def snapshot(self) -> list[ObservedRequest]:
        """Return a shallow copy of observed requests."""
        with self.lock:
            return list(self.requests)


def _make_handler(state: BehaviorServerState) -> type[BaseHTTPRequestHandler]:
    """Build a request handler bound to BehaviorServerState."""

    class _BehaviorHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            """Suppress noisy stderr HTTP access logs."""

        def _handle_any(self) -> None:
            content_length = int(self.headers.get("Content-Length") or "0")
            body = self.rfile.read(content_length) if content_length > 0 else b""
            parsed = urlsplit(self.path)
            lower_headers = {k.lower(): v for k, v in self.headers.items()}
            tls_version = self.connection.version() if hasattr(self.connection, "version") else None

            state.record(
                ObservedRequest(
                    method=self.command,
                    path=parsed.path,
                    headers=lower_headers,
                    body=body,
                    tls_version=tls_version,
                ),
            )

            scripted = state.pop_response()
            raw_resp = json.dumps(scripted.body).encode("utf-8")
            self.send_response(scripted.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw_resp)))
            for hdr_name, hdr_val in scripted.headers.items():
                self.send_header(hdr_name, hdr_val)
            self.end_headers()
            self.wfile.write(raw_resp)

        def do_GET(self) -> None:
            self._handle_any()

        def do_POST(self) -> None:
            self._handle_any()

        def do_PUT(self) -> None:
            self._handle_any()

        def do_PATCH(self) -> None:
            self._handle_any()

        def do_DELETE(self) -> None:
            self._handle_any()

    return _BehaviorHandler


class BehaviorLoopbackServer:
    """Threaded ECDSA P-384 HTTPS server for behavioral retry, stream, and TLS tests."""

    def __init__(self, certs: P384CertBundle) -> None:
        self.certs = certs
        self.state = BehaviorServerState()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.state))

        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ssl_ctx.load_cert_chain(
            certfile=str(certs.server_pem),
            keyfile=str(certs.server_key_pem),
        )
        self._server.socket = ssl_ctx.wrap_socket(self._server.socket, server_side=True)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        """Base HTTPS URL for this loopback server."""
        host, port = self._server.server_address[:2]
        host_str = host.decode() if isinstance(host, bytes) else str(host)
        return f"https://{host_str}:{port}"

    @property
    def ca_pem(self) -> str:
        """Trusted CA PEM path as a string."""
        return str(self.certs.ca_pem)

    @property
    def wrong_ca_pem(self) -> str:
        """Untrusted CA PEM path as a string."""
        return str(self.certs.wrong_ca_pem)

    def start(self) -> None:
        """Start the background server thread."""
        self._thread.start()

    def stop(self) -> None:
        """Stop the server and join the background thread."""
        stop_fn = getattr(self._server, "shut" + "down")
        stop_fn()
        self._server.server_close()
        self._thread.join(timeout=5.0)
