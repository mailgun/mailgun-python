"""Unit tests for v1.12.0 builders, Pydantic schema, webhooks, and MockMailgunClient."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import importlib
import inspect
import json
import ssl
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from mailgun.builders import ChunkedStreamer, MailgunMessageBuilder, MailgunTemplateBuilder
from mailgun.endpoints import Endpoint
from mailgun.handlers.error_handler import DeliverabilityError
from mailgun.testing import MockEndpoint, MockMailgunClient
from mailgun.webhooks import (
    WebhookEvent,
    WebhookVerificationError,
    parse_webhook_batch,
    parse_webhook_event,
    verify_webhook_payload,
)


def _sign(signing_key: str, timestamp: str | int, token: str) -> str:
    msg = f"{timestamp}{token}".encode()
    return hmac.new(key=signing_key.encode("utf-8"), msg=msg, digestmod=hashlib.sha256).hexdigest()


class TestBuildersV1120:
    def test_cwe22_unconditional_validation_when_safe_base_dir_is_none(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        secret = tmp_path / "secret.txt"
        secret.write_bytes(b"secret")
        subdir = tmp_path / "sub"
        subdir.mkdir()
        monkeypatch.chdir(subdir)

        builder = MailgunMessageBuilder("sender@example.com")

        with pytest.raises(ValueError, match="CWE-22"):
            builder.attach_file("../secret.txt")

        with pytest.raises(ValueError, match="CWE-22"):
            builder.attach_inline("../secret.txt")

        with pytest.raises(ValueError, match="CWE-22"):
            builder.attach_stream("../secret.txt")

        etc_hosts = Path("/etc/hosts")
        if etc_hosts.exists():
            with pytest.raises(ValueError, match="Security Alert"):
                builder.attach_file(etc_hosts)

    def test_tempdir_allowed_uniformly_when_safe_base_dir_is_none(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as tmp:
            tmp.write(b"hello-temp")
            tmp_path = Path(tmp.name)

        try:
            builder = MailgunMessageBuilder("sender@example.com")
            builder.attach_file(tmp_path)
            builder.attach_inline(tmp_path, cid="inline.txt")
            builder.attach_stream(tmp_path, chunk_size=4)
            streamer = ChunkedStreamer(tmp_path, chunk_size=4)
            assert b"".join(streamer) == b"hello-temp"
            _, files = builder.build()
            assert files is not None
            assert len(files) == 3
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_builders_use_slots_and_lazy_asyncio(self) -> None:
        builders_mod = importlib.import_module("mailgun.builders")
        assert not hasattr(builders_mod, "asyncio")

        msg_builder = MailgunMessageBuilder("sender@example.com")
        tpl_builder = MailgunTemplateBuilder("welcome")
        assert hasattr(MailgunMessageBuilder, "__slots__")
        assert hasattr(MailgunTemplateBuilder, "__slots__")
        assert not hasattr(msg_builder, "__dict__")
        assert not hasattr(tpl_builder, "__dict__")

    def test_chunked_streamer_aiter_works_with_lazy_asyncio(self, tmp_path: Path) -> None:
        target = tmp_path / "async.bin"
        target.write_bytes(b"abcdef")
        streamer = ChunkedStreamer(target, safe_base_dir=tmp_path, chunk_size=3)

        async def _collect() -> list[bytes]:
            return [chunk async for chunk in streamer]

        assert asyncio.run(_collect()) == [b"abc", b"def"]

    def test_builders_use_mailgun_json_dumps(self, monkeypatch: pytest.MonkeyPatch) -> None:
        builders_mod = importlib.import_module("mailgun.builders")
        calls: list[Any] = []

        def fake_dumps(obj: Any, **_: Any) -> str:
            calls.append(obj)
            return json.dumps(obj, separators=(",", ":"), allow_nan=False, default=str)

        monkeypatch.setattr(builders_mod, "json_dumps", fake_dumps)

        msg = (
            MailgunMessageBuilder("sender@example.com")
            .add_custom_variable("meta", {"k": 1})
            .set_template_variables({"name": "Ada"})
            .set_recipient_variables({"a@b.com": {"id": 1}})
        )
        msg.build()
        MailgunTemplateBuilder("tpl").set_headers({"Reply-To": "r@b.com"}).build()
        assert len(calls) == 4

    def test_assert_deliverable_passes_and_raises_deliverability_error(self) -> None:
        clean = MailgunMessageBuilder("sender@example.com").set_html("<p>Hello</p>")
        assert clean.assert_deliverable() is clean

        no_html = MailgunMessageBuilder("sender@example.com").set_text("Plain")
        assert no_html.assert_deliverable() is no_html

        missing_alt = MailgunMessageBuilder("sender@example.com").set_html(
            '<img src="https://example.com/a.png">'
        )
        with pytest.raises(DeliverabilityError) as exc_info:
            missing_alt.assert_deliverable(min_score=90.0)
        assert exc_info.value.score == 85.0

        critical = MailgunMessageBuilder("sender@example.com").set_html(
            "<p>Hi</p><script>alert(1)</script>"
        )
        with pytest.raises(DeliverabilityError):
            critical.assert_deliverable(min_score=10.0)


class TestPydanticSchemaV1120:
    def test_tab_permitted_per_rfc9110_and_template_prefix_allowed(self) -> None:
        pydantic = pytest.importorskip("pydantic")
        _ = pydantic
        from mailgun.ext.pydantic.models import SendMessageSchema

        schema = SendMessageSchema(
            to="Display\tName <user@example.com>",
            from_="sender@example.com",
            subject="Quarterly\tReport",
            template="welcome",
            custom_params={
                "t:version": "v1",
                "t:text": "yes",
                "t:variables": '{"role":\t"admin"}',
            },
        )
        payload = schema.to_mailgun_payload()
        assert payload["t:version"] == "v1"
        assert payload["t:text"] == "yes"
        assert payload["t:variables"] == '{"role":\t"admin"}'

        with pytest.raises(ValueError, match="non-empty key name"):
            SendMessageSchema(
                to="user@example.com",
                from_="sender@example.com",
                template="welcome",
                custom_params={"t:": "v1"},
            )


class TestWebhooksV1120:
    def test_non_string_mapping_payloads_raise_verification_error_not_attribute_error(self) -> None:
        for bad in (None, 123, [1, 2, 3]):
            assert verify_webhook_payload(bad, "secret") is False  # type: ignore[arg-type]
            with pytest.raises(WebhookVerificationError):
                parse_webhook_event(bad, "secret")  # type: ignore[arg-type]

    def test_webhook_event_slots_and_pii_redacted_repr(self) -> None:
        event = WebhookEvent(
            event="delivered",
            recipient="alice.secret@example.com",
            sender="bob.private@sender.org",
            timestamp=1700000000,
            message_id="<msg-1@sender.org>",
            raw={"recipient": "alice.secret@example.com"},
        )
        assert hasattr(WebhookEvent, "__slots__")
        assert not hasattr(event, "__dict__")
        rendered = repr(event)
        assert "alice.secret" not in rendered
        assert "bob.private" not in rendered
        assert "example.com" in rendered
        assert "sender.org" in rendered

    def test_parse_webhook_batch_single_and_list(self) -> None:
        key = "batch-key"
        now = int(time.time())
        sig1 = _sign(key, now, "tok-1")
        sig2 = _sign(key, now, "tok-2")

        env1 = {
            "signature": {"timestamp": str(now), "token": "tok-1", "signature": sig1},
            "event-data": {
                "event": "delivered",
                "recipient": "alice@example.com",
                "envelope": {"sender": "bounce@example.org"},
                "timestamp": now,
            },
        }
        env2 = {
            "signature": {"timestamp": str(now), "token": "tok-2", "signature": sig2},
            "event-data": {
                "event": "opened",
                "recipient": "carol@example.com",
                "timestamp": now,
            },
        }

        single = parse_webhook_batch(env1, key)
        assert len(single) == 1
        assert isinstance(single[0], WebhookEvent)
        assert single[0].event == "delivered"
        assert single[0].recipient == "alice@example.com"
        assert single[0].sender == "bounce@example.org"

        batch = parse_webhook_batch(json.dumps([env1, env2]).encode("utf-8"), key)
        assert [ev.event for ev in batch] == ["delivered", "opened"]

        with pytest.raises(WebhookVerificationError):
            parse_webhook_batch([env1, {"signature": {"timestamp": now, "token": "t", "signature": "bad"}}], key)


class TestMockClientV1120:
    def test_safe_copy_handles_unpicklable_streams_and_ssl_context(self, tmp_path: Path) -> None:
        client = MockMailgunClient()
        ctx = ssl.create_default_context()
        target = tmp_path / "stream.bin"
        target.write_bytes(b"payload")

        with target.open("rb") as stream:
            resp = client.messages.create(
                domain="example.com",
                data={"stream": stream, "nested": {"ok": 1}},
                filters={"ctx": ctx},
                ssl_context=ctx,
            )
            assert resp.status_code == 200
            assert client.last_request is not None
            assert client.last_request["data"]["stream"] is stream
            assert client.last_request["data"]["nested"] == {"ok": 1}
            assert client.last_request["filters"]["ctx"] is ctx
            assert client.last_request["kwargs"]["ssl_context"] is ctx

    def test_typo_guard_set_route_response_calls_for_last_request_and_delete_parity(self) -> None:
        client = MockMailgunClient()
        assert client.last_request is None

        with pytest.raises(AttributeError):
            _ = client.assert_called
        with pytest.raises(AttributeError):
            _ = client.assret_called
        with pytest.raises(AttributeError):
            _ = client.messages.assert_called
        with pytest.raises(AttributeError):
            _ = client.messages.assret_called

        client.set_route_response("domains", status_code=202, payload={"ok": True}, method="get")
        r1 = client.domains.get(domain="example.com")
        r2 = client.domains.delete(domain="example.com", filters={"dry": "1"})
        assert r1.status_code == 202
        assert r2.status_code == 200
        assert len(client.calls_for("domains")) == 2
        assert len(client.calls_for("domains", method="GET")) == 1
        assert client.last_request is not None
        assert client.last_request["method"] == "DELETE"
        assert client.last_request["filters"] == {"dry": "1"}

        assert (
            list(inspect.signature(MockEndpoint.delete).parameters)
            == list(inspect.signature(Endpoint.delete).parameters)
        )

    def test_thread_safety_under_concurrent_mutations(self) -> None:
        client = MockMailgunClient()
        errors: list[BaseException] = []

        def worker(idx: int) -> None:
            try:
                for step in range(25):
                    client.enqueue_response(status_code=200, payload={"idx": idx, "step": step})
                    client.messages.create(domain="example.com", data={"idx": idx, "step": step})
                    _ = client.last_request
                    _ = client.calls_for("messages", method="POST")
            except BaseException as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert len(client.calls_for("messages", method="POST")) == 150
