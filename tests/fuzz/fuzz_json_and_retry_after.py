#!/usr/bin/env python3
"""Fuzzer for mailgun._json codec and RetryPolicy Retry-After parsing."""

from __future__ import annotations

import json
import logging
import math
import sys

import atheris


with atheris.instrument_imports():
    from mailgun import _json as mailgun_json
    from mailgun.config import RetryPolicy


logging.disable(logging.CRITICAL)


def TestOneInput(data: bytes) -> None:
    """Fuzz JSON serialization/deserialization and Retry-After delay computation."""
    if len(data) < 4:
        return

    fdp = atheris.FuzzedDataProvider(data)
    raw_text = fdp.ConsumeUnicodeNoSurrogates(128)
    retry_after_header = fdp.ConsumeUnicodeNoSurrogates(48)
    attempt = fdp.ConsumeIntInRange(0, 10)
    fdp.PickValueInList([200, 429, 500, 502, 503, 504])

    try:
        parsed = mailgun_json.loads(raw_text)
        mailgun_json.dumps(parsed)
    except (json.JSONDecodeError, TypeError, ValueError, OverflowError):
        # Expected decoding/encoding errors for arbitrary fuzzed JSON payloads.
        pass

    policy = RetryPolicy(max_retries=3, base_delay=0.1, max_delay=5.0, max_retry_after=10.0)
    try:
        delay = policy.calculate_delay(attempt)
        assert isinstance(delay, float)
        assert math.isfinite(delay)
        assert delay >= 0.0

        parsed_retry_after = policy.parse_retry_after(retry_after_header)
        if parsed_retry_after is not None:
            assert math.isfinite(parsed_retry_after)
            assert 0.0 <= parsed_retry_after <= policy.max_retry_after
    except (TypeError, ValueError, OverflowError):
        # Expected rejection of malformed Retry-After header inputs.
        pass


if __name__ == "__main__":
    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
