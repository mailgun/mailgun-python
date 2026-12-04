"""Synchronous local loopback behavioral tests for transport, retries, streams, and config."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

import pytest

from mailgun.builders import ChunkedStreamer, MailgunMessageBuilder
from mailgun.client import Client
from mailgun.config import RetryPolicy
from mailgun.security import SecurityGuard
from tests.integration.local_loopback._servers import BehaviorLoopbackServer, ScriptedResponse


if TYPE_CHECKING:
    from pathlib import Path


def test_sync_retry_after_429_rewinds_bytes_io_and_preserves_idempotency_key(
    behavior_server: BehaviorLoopbackServer,
) -> None:
    """429 Retry-After must rewind BytesIO attachments and preserve Idempotency-Key across retries."""
    behavior_server.state.enqueue(
        ScriptedResponse(
            status=429,
            body={"message": "rate limited"},
            headers={"Retry-After": "0"},
        ),
        ScriptedResponse(status=200, body={"id": "msg-1", "message": "Queued. Thank you."}),
    )

    attachment_bytes = b"sync-bytesio-payload-" * 32
    stream = io.BytesIO(attachment_bytes)
    tls_ctx = SecurityGuard.create_tls_context(ca_bundle=behavior_server.ca_pem)
    policy = RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.01)

    with Client(
        auth=("api", "loopback-test-key"),
        api_url=behavior_server.base_url,
        ssl_context=tls_ctx,
        retry_policy=policy,
    ) as client:
        resp = client.messages.create(
            domain="example.com",
            data={
                "from": "sender@example.com",
                "to": "rcpt@example.com",
                "subject": "Retry BytesIO",
                "text": "hello",
            },
            files=[("attachment", ("report.bin", stream, "application/octet-stream"))],
            headers={"Idempotency-Key": "idem-sync-bytesio-1"},
        )

    assert resp.status_code == 200
    requests_seen = behavior_server.state.snapshot()
    assert len(requests_seen) == 2
    assert requests_seen[0].headers["idempotency-key"] == "idem-sync-bytesio-1"
    assert requests_seen[1].headers["idempotency-key"] == "idem-sync-bytesio-1"
    assert attachment_bytes in requests_seen[0].body
    assert attachment_bytes in requests_seen[1].body


def test_sync_retry_after_429_rewinds_chunked_streamer(
    behavior_server: BehaviorLoopbackServer,
    tmp_path: Path,
) -> None:
    """429 Retry-After must rewind ChunkedStreamer attachments across retries."""
    behavior_server.state.enqueue(
        ScriptedResponse(
            status=429,
            body={"message": "slow down"},
            headers={"Retry-After": "0"},
        ),
        ScriptedResponse(status=200, body={"id": "msg-chunked", "message": "Queued. Thank you."}),
    )

    payload_file = tmp_path / "chunked.bin"
    raw_bytes = b"chunked-streamer-data-" * 64
    payload_file.write_bytes(raw_bytes)

    class _RequestsChunkedStreamer(ChunkedStreamer):
        """Adapter exposing default size=-1 on read() for requests/urllib3."""

        def read(self, size: int = -1) -> bytes:
            return super().read(size)

    streamer = _RequestsChunkedStreamer(
        str(payload_file),
        safe_base_dir=str(tmp_path),
        chunk_size=256,
    )
    tls_ctx = SecurityGuard.create_tls_context(ca_bundle=behavior_server.ca_pem)
    policy = RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.01)

    with Client(
        auth=("api", "loopback-test-key"),
        api_url=behavior_server.base_url,
        ssl_context=tls_ctx,
        retry_policy=policy,
    ) as client:
        resp = client.messages.create(
            domain="example.com",
            data={
                "from": "sender@example.com",
                "to": "rcpt@example.com",
                "subject": "Retry ChunkedStreamer",
                "text": "hello",
            },
            files={"attachment": ("chunked.bin", streamer, "application/octet-stream")},
        )

    assert resp.status_code == 200
    requests_seen = behavior_server.state.snapshot()
    assert len(requests_seen) == 2
    assert raw_bytes in requests_seen[0].body
    assert raw_bytes in requests_seen[1].body


def test_sync_message_builder_and_schema_delivery(
    behavior_server: BehaviorLoopbackServer,
) -> None:
    """MailgunMessageBuilder and SendMessageSchema deliver valid payloads over P-384 HTTPS."""
    pytest.importorskip("pydantic")
    from mailgun.ext.pydantic.models import SendMessageSchema

    tls_ctx = SecurityGuard.create_tls_context(ca_bundle=behavior_server.ca_pem)

    builder = (
        MailgunMessageBuilder("sender@example.com")
        .add_recipient("rcpt@example.com")
        .set_subject("Builder Delivery")
        .set_text("Body from builder")
    )
    payload, files = builder.build()
    assert "h:X-Idempotency-Key" in payload

    schema = SendMessageSchema(
        from_="schema@example.com",
        to="rcpt@example.com",
        subject="Schema Delivery",
        text="Body from schema",
    )
    schema_payload = schema.to_mailgun_payload()

    with Client(
        auth=("api", "loopback-test-key"),
        api_url=behavior_server.base_url,
        ssl_context=tls_ctx,
    ) as client:
        resp1 = client.messages.create(domain="example.com", data=payload, files=files or None)
        resp2 = client.messages.create(domain="example.com", data=schema_payload)

    assert resp1.status_code == 200
    assert resp2.status_code == 200
    requests_seen = behavior_server.state.snapshot()
    assert len(requests_seen) == 2
    assert b"Builder+Delivery" in requests_seen[0].body
    assert b"Schema+Delivery" in requests_seen[1].body


def test_sync_user_agent_trust_env_and_ping_probe(
    behavior_server: BehaviorLoopbackServer,
) -> None:
    """Custom user_agent prefix, trust_env=False, and ping() probe behave as documented."""
    behavior_server.state.enqueue(
        ScriptedResponse(status=200, body={"items": []}),
        ScriptedResponse(status=503, body={"message": "unavailable"}),
    )
    tls_ctx = SecurityGuard.create_tls_context(ca_bundle=behavior_server.ca_pem)
    no_retry = RetryPolicy(max_retries=0)

    with Client(
        auth=("api", "loopback-test-key"),
        api_url=behavior_server.base_url,
        ssl_context=tls_ctx,
        user_agent="LoopbackApp/1.0",
        trust_env=False,
        retry_policy=no_retry,
    ) as client:
        assert client._ensure_session().trust_env is False
        assert client.ping() is True
        assert client.ping() is False

    requests_seen = behavior_server.state.snapshot()
    assert len(requests_seen) == 2
    assert requests_seen[0].headers["user-agent"].startswith("LoopbackApp/1.0 mailgun-api-python/")
