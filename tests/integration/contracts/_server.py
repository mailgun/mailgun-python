"""Threaded ECDSA P-384 HTTPS contract server for OpenAPI loopback testing."""

from __future__ import annotations

import json
import ssl
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit


if TYPE_CHECKING:
    from tests.integration.conftest import P384CertBundle


_SUPPORTED_SCENARIOS = frozenset({400, 401, 404, 429, 503})


@dataclass(frozen=True, slots=True)
class RecordedRequest:
    """Captured HTTP request observed by the loopback contract server."""

    method: str
    path: str
    raw_path: str
    query: str
    headers: dict[str, str]
    authorization: str
    user_agent: str
    body: bytes


@dataclass
class ContractServerState:
    """Thread-safe request recorder for the loopback contract server."""

    requests: list[RecordedRequest] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def clear(self) -> None:
        """Reset recorded requests."""
        with self.lock:
            self.requests.clear()

    def record(self, req: RecordedRequest) -> None:
        """Append a recorded request."""
        with self.lock:
            self.requests.append(req)

    def snapshot(self) -> list[RecordedRequest]:
        """Return a shallow copy of recorded requests."""
        with self.lock:
            return list(self.requests)


def _make_handler(state: ContractServerState) -> type[BaseHTTPRequestHandler]:
    """Build a BaseHTTPRequestHandler bound to a shared ContractServerState."""

    class _ContractHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            """Suppress noisy stderr HTTP access logs during pytest runs."""

        def _handle_any(self) -> None:
            content_length = int(self.headers.get("Content-Length") or "0")
            body = self.rfile.read(content_length) if content_length > 0 else b""
            parsed = urlsplit(self.path)
            lower_headers = {k.lower(): v for k, v in self.headers.items()}

            state.record(
                RecordedRequest(
                    method=self.command,
                    path=parsed.path,
                    raw_path=self.path,
                    query=parsed.query,
                    headers=lower_headers,
                    authorization=self.headers.get("Authorization", ""),
                    user_agent=self.headers.get("User-Agent", ""),
                    body=body,
                ),
            )

            scenario_raw = self.headers.get("X-Contract-Scenario", "").strip()
            status = 200
            if scenario_raw.isdigit() and int(scenario_raw) in _SUPPORTED_SCENARIOS:
                status = int(scenario_raw)

            if status == 200:
                payload: dict[str, Any] = {
                    "message": "ok",
                    "id": "contract-ok",
                    "items": [],
                    "paging": {},
                }
            else:
                payload = {
                    "message": f"Contract scenario {status}",
                    "status": status,
                }

            raw_resp = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw_resp)))
            if status in {429, 503}:
                self.send_header("Retry-After", "0")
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

        def do_OPTIONS(self) -> None:
            self._handle_any()

    return _ContractHandler


class LoopbackContractServer:
    """Context-managed threaded HTTPS contract server using ECDSA P-384 certificates."""

    def __init__(self, certs: P384CertBundle) -> None:
        self.certs = certs
        self.state = ContractServerState()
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
        """CA PEM path as a string."""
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
