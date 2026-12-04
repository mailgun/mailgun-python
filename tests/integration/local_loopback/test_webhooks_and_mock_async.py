"""Asynchronous local loopback tests for webhook verification and MockMailgunClient."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import TYPE_CHECKING

import pytest

from mailgun.client import AsyncClient
from mailgun.security import SecurityGuard
from mailgun.testing import MockMailgunClient, MockResponse
from mailgun.webhooks import (
    WebhookVerificationError,
    parse_webhook_event,
    verify_webhook_payload,
    verify_webhook_signature,
)


if TYPE_CHECKING:
    from tests.integration.local_loopback._servers import BehaviorLoopbackServer


def _sign_webhook(signing_key: str, timestamp: str, token: str) -> str:
    digest = hmac.new(
        signing_key.encode("utf-8"),
        f"{timestamp}{token}".encode(),
        hashlib.sha256,
    )
    return digest.hexdigest()


async def test_async_webhook_hmac_verification_and_loopback_registration(
    behavior_server: BehaviorLoopbackServer,
) -> None:
    """Verify HMAC-SHA256 webhook helpers and async loopback webhook endpoint registration."""
    signing_key = "test-signing-key-value"
    timestamp = str(int(time.time()))
    token = "loopback-token-123"
    signature = _sign_webhook(signing_key, timestamp, token)

    assert verify_webhook_signature(signing_key, token, timestamp, signature) is True

    payload = {
        "signature": {"timestamp": timestamp, "token": token, "signature": signature},
        "event-data": {"event": "delivered", "recipient": "user@example.com"},
    }
    assert verify_webhook_payload(payload, signing_key) is True
    event = parse_webhook_event(payload, signing_key)
    assert event["event"] == "delivered"

    bad_payload = {
        "signature": {"timestamp": timestamp, "token": token, "signature": "0" * 64},
        "event-data": {"event": "delivered"},
    }
    with pytest.raises(WebhookVerificationError):
        parse_webhook_event(bad_payload, signing_key)

    tls_ctx = SecurityGuard.create_tls_context(ca_bundle=behavior_server.ca_pem)
    async with AsyncClient(
        auth=("api", "loopback-test-key"),
        api_url=behavior_server.base_url,
        ssl_context=tls_ctx,
    ) as client:
        resp = await client.account_webhooks.create(
            data={"url": "https://hooks.example.com/mailgun", "event_types": ["delivered"]},
        )
    assert resp.status_code == 200
    assert behavior_server.state.snapshot()[0].path == "/v1/webhooks"


async def test_async_mock_mailgun_client_recording_and_streaming() -> None:
    """Verify MockMailgunClient async request recording, queued responses, and stream()."""
    async with MockMailgunClient(auth=("api", "mock-key")) as mock_client:
        mock_client.enqueue_response(
            MockResponse(
                status_code=200,
                _payload={"items": [{"id": "evt-1"}, {"id": "evt-2"}], "paging": {}},
            ),
        )
        items = [item async for item in mock_client.events.stream(domain="example.com")]
        assert [item["id"] for item in items] == ["evt-1", "evt-2"]
        assert len(mock_client.sent_requests) == 1
        assert mock_client.sent_requests[0]["method"] == "GET"
