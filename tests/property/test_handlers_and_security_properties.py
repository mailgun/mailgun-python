"""Expanded Hypothesis property tests for handlers, RetryPolicy, Pydantic, and IdempotencyGuard."""

from __future__ import annotations

import operator
import time
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mailgun.config import RetryPolicy
from mailgun.handlers.bounce_classification_handler import handle_bounce_classification
from mailgun.handlers.default_handler import handle_default
from mailgun.handlers.domains_handler import (
    handle_dkimkeys,
    handle_domainlist,
    handle_domains,
    handle_mailboxes_credentials,
    handle_sending_queues,
    handle_webhooks,
)
from mailgun.handlers.email_validation_handler import handle_address_validate
from mailgun.handlers.error_handler import ApiError
from mailgun.handlers.inbox_placement_handler import handle_inbox
from mailgun.handlers.ip_pools_handler import handle_ippools
from mailgun.handlers.ips_handler import handle_ips
from mailgun.handlers.keys_handler import handle_keys
from mailgun.handlers.mailinglists_handler import handle_lists
from mailgun.handlers.messages_handler import handle_resend_message
from mailgun.handlers.metrics_handler import handle_metrics
from mailgun.handlers.routes_handler import handle_routes
from mailgun.handlers.suppressions_handler import (
    handle_bounces,
    handle_complaints,
    handle_unsubscribes,
    handle_whitelists,
)
from mailgun.handlers.tags_handler import handle_tags
from mailgun.handlers.templates_handler import handle_templates
from mailgun.handlers.users_handler import handle_users
from mailgun.security import IdempotencyGuard


pytest.importorskip("pydantic")

from mailgun.ext.pydantic.models import SendMessageSchema


ALL_HANDLERS: tuple[Any, ...] = (
    handle_bounce_classification,
    handle_default,
    handle_dkimkeys,
    handle_domainlist,
    handle_domains,
    handle_mailboxes_credentials,
    handle_sending_queues,
    handle_webhooks,
    handle_address_validate,
    handle_inbox,
    handle_ippools,
    handle_ips,
    handle_keys,
    handle_lists,
    handle_resend_message,
    handle_metrics,
    handle_routes,
    handle_bounces,
    handle_complaints,
    handle_unsubscribes,
    handle_whitelists,
    handle_tags,
    handle_templates,
    handle_users,
)


class TestHandlerSecurityProperties:
    """Property tests ensuring all handlers safely handle None, Unicode, and control chars."""

    @given(
        domain=st.one_of(st.none(), st.text(max_size=64)),
        method=st.one_of(st.none(), st.sampled_from(["GET", "POST", "PUT", "DELETE", "PATCH"])),
    )  # type: ignore[untyped-decorator]
    @settings(max_examples=40, deadline=None)  # type: ignore[untyped-decorator]
    def test_all_handlers_never_crash_unhandled(
        self, domain: str | None, method: str | None
    ) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": ["domains"]}
        for handler in ALL_HANDLERS:
            try:
                res = handler(url, domain, method)
                assert isinstance(res, str)
            except (ApiError, ValueError, TypeError):
                # Intentional property bound: handlers must only raise controlled SDK/validation errors
                pass


class TestRetryPolicyProperties:
    """Property tests for RetryPolicy clamping and monotonicity."""

    @given(
        max_retries=st.integers(min_value=0, max_value=50),
        base_delay=st.floats(min_value=0.0, max_value=10.0, allow_nan=False, allow_infinity=False),
        max_delay=st.floats(min_value=0.0, max_value=60.0, allow_nan=False, allow_infinity=False),
        max_retry_after=st.floats(
            min_value=0.0, max_value=120.0, allow_nan=False, allow_infinity=False
        ),
        header_val=st.floats(
            min_value=-10.0, max_value=500.0, allow_nan=False, allow_infinity=False
        ),
    )  # type: ignore[untyped-decorator]
    def test_retry_policy_clamping_and_bounds(
        self,
        max_retries: int,
        base_delay: float,
        max_delay: float,
        max_retry_after: float,
        header_val: float,
    ) -> None:
        policy = RetryPolicy(
            max_retries=max_retries,
            base_delay=base_delay,
            max_delay=max_delay,
            max_retry_after=max_retry_after,
        )
        assert 0 <= policy.max_retries <= 20
        delay = policy.calculate_delay(3)
        assert 0.0 <= delay <= policy.max_delay

        parsed = policy.parse_retry_after(str(header_val))
        assert parsed is not None
        assert 0.0 <= parsed <= policy.max_retry_after


class TestPydanticAndIdempotencyProperties:
    """Property tests for SendMessageSchema linear-time validation and IdempotencyGuard."""

    @given(
        local=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789._-", min_size=1, max_size=200),
        sub=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=50),
    )  # type: ignore[untyped-decorator]
    def test_send_message_schema_linear_time_email_validation(self, local: str, sub: str) -> None:
        email = f"{local}@{sub}.example.com"
        t0 = time.perf_counter()
        schema = SendMessageSchema(to=email, from_="sender@example.com", text="ok")
        assert time.perf_counter() - t0 < 0.05
        assert schema.to == email

    @given(
        items=st.lists(
            st.tuples(
                st.text(alphabet="abcdef", min_size=1, max_size=5),
                st.integers(min_value=0, max_value=100),
            ),
            min_size=1,
            max_size=10,
            unique_by=operator.itemgetter(0),
        )
    )  # type: ignore[untyped-decorator]
    def test_idempotency_guard_dict_permutation_invariance(
        self, items: list[tuple[str, int]]
    ) -> None:
        d1 = {f"v:{k}": v for k, v in items}
        d2 = {f"v:{k}": v for k, v in reversed(items)}
        k1 = IdempotencyGuard.generate_key(domain="example.com", payload=d1)
        k2 = IdempotencyGuard.generate_key(domain="example.com", payload=d2)
        assert k1 == k2
