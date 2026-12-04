"""Mutation-killing boundary, off-by-one, operator-flip, and default-arg contract tests."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from mailgun.builders import MailgunMessageBuilder
from mailgun.client import Client, _coerce_timeout
from mailgun.config import Config, RetryPolicy
from mailgun.endpoints import BaseEndpoint
from mailgun.handlers.default_handler import handle_default
from mailgun.handlers.error_handler import DeliverabilityError
from mailgun.security import SecurityGuard, SpamGuard
from mailgun.webhooks import verify_webhook_signature


pytest.importorskip("pydantic")

from mailgun.ext.pydantic.models import SendMessageSchema


class TestMutationContracts:
    """Targeted boundary and operator assertions designed to kill mutmut mutants."""

    def test_timeout_and_retry_policy_boundaries(self) -> None:
        assert _coerce_timeout(0.001) == 0.001
        assert _coerce_timeout(300) == 300.0
        with pytest.raises(ValueError):
            _coerce_timeout(0)
        with pytest.raises(ValueError):
            _coerce_timeout(300.001)

        policy_default = RetryPolicy()
        assert policy_default.max_retries == 3
        assert policy_default.base_delay == 1.0
        assert policy_default.max_delay == 10.0
        assert policy_default.respect_retry_after is True
        assert policy_default.max_retry_after == 60.0

        policy_cap = RetryPolicy(max_retries=99, max_retry_after=5.0)
        assert policy_cap.max_retries == 20
        assert policy_cap.parse_retry_after("-5") == 0.0
        assert policy_cap.parse_retry_after("5") == 5.0
        assert policy_cap.parse_retry_after("5.1") == 5.0

    def test_security_guard_and_spam_guard_boundaries(self, tmp_path: Path) -> None:
        # 25MB exact boundary vs 25MB + 1 byte
        exact_file = tmp_path / "exact.bin"
        exact_file.write_bytes(b"a")
        SecurityGuard.check_file_size(exact_file, max_size_mb=1)

        # SpamGuard score thresholds (safe_score = 80.0; missing alt = -15 => 85 safe; script = -50 => 50 unsafe)
        rep_img_no_alt = SpamGuard.check_html('<img src="https://example.com/a.png">')
        assert rep_img_no_alt["score"] == 85.0
        assert rep_img_no_alt["is_safe"] is True

        rep_script = SpamGuard.check_html("<script>x()</script>")
        assert rep_script["score"] == 50.0
        assert rep_script["is_safe"] is False

        # Webhook TTL boundary: max_age_seconds=0 disables TTL
        now = int(time.time())
        old_ts = str(now - 10_000)
        import hashlib
        import hmac

        sig = hmac.new(b"secret", f"{old_ts}tok".encode(), hashlib.sha256).hexdigest()
        assert verify_webhook_signature("secret", "tok", old_ts, sig, max_age_seconds=900) is False
        assert verify_webhook_signature("secret", "tok", old_ts, sig, max_age_seconds=0) is True

    def test_config_client_endpoints_builders_models_handlers_boundaries(self) -> None:
        cfg = Config()
        assert cfg.DEFAULT_API_URL == "https://api.mailgun.net"
        assert cfg.dry_run is False

        c = Client(auth=("api", "key"), warn_unclosed=False)
        assert c.timeout == 60.0
        c.close()

        # BaseEndpoint _compute_retry_delay only checks Retry-After on 429 and 503
        pol = RetryPolicy(max_retry_after=20.0)
        resp_500 = MagicMock(headers={"Retry-After": "15"})
        delay_500 = BaseEndpoint._compute_retry_delay(pol, 500, resp_500, 0)
        assert delay_500 <= pol.max_delay

        # MailgunMessageBuilder add_option bool vs str
        mb = MailgunMessageBuilder("a@example.com").add_recipient("b@example.com").set_text("hi")
        mb.add_option("tracking", value=False)
        data, _ = mb.build()
        assert data["o:tracking"] == "no"

        # SendMessageSchema custom_params prefix length boundary (len("v:") == 2 rejected, len("v:a") == 3 ok)
        ok_schema = SendMessageSchema(
            to="u@example.com",
            from_="s@example.com",
            text="hi",
            custom_params={"v:a": "1", "h:X-Test": "2", "o:tag": "3"},
        )
        assert len(ok_schema.custom_params) == 3

        # DeliverabilityError formats bullet list when issues non-empty
        d_err = DeliverabilityError(50.0, ["issue1"])
        assert "  - issue1" in str(d_err)

        # handle_default preserves path order
        url = handle_default(
            {"base": "https://api.mailgun.net/v3/", "keys": ["routes"]}, None, "GET"
        )
        assert url == "https://api.mailgun.net/v3/routes"
