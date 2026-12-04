#!/usr/bin/env python3
"""Fuzzer for TLS context configuration, resolve_tls_verify, and attachment/stream safety."""

from __future__ import annotations

import io
import logging
import ssl
import sys

import atheris


with atheris.instrument_imports():
    from mailgun.security import SecurityGuard


logging.disable(logging.CRITICAL)


def TestOneInput(data: bytes) -> None:
    """Fuzz TLS verify resolution, TLS context options, and attachment path checks."""
    if len(data) < 6:
        return

    fdp = atheris.FuzzedDataProvider(data)
    verify_choice = fdp.ConsumeIntInRange(0, 3)
    if verify_choice == 0:
        verify_arg: object = True
    elif verify_choice == 1:
        verify_arg = False
    elif verify_choice == 2:
        verify_arg = None
    else:
        verify_arg = fdp.ConsumeUnicodeNoSurrogates(48)

    try:
        SecurityGuard.resolve_tls_verify(verify_arg)
    except ValueError:
        # Expected rejection of insecure verify=False/None or invalid CA paths.
        pass

    allow_256 = fdp.PickValueInList([True, False, None])
    try:
        ctx = SecurityGuard.create_tls_context(allow_256bit_ecc=allow_256)
        assert isinstance(ctx, ssl.SSLContext)
        assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
    except (ssl.SSLError, ValueError, OSError):
        # Expected SSL/OS errors on constrained OpenSSL environments.
        pass

    candidate_path = fdp.ConsumeUnicodeNoSurrogates(64)
    try:
        SecurityGuard.validate_attachment_path(candidate_path)
    except (ValueError, OSError):
        # Expected rejection of traversal/non-existent attachment paths.
        pass

    payload = fdp.ConsumeBytes(64)
    buf = io.BytesIO(payload)
    start_pos = buf.tell()
    _ = buf.read(fdp.ConsumeIntInRange(0, len(payload)))
    buf.seek(start_pos)
    assert buf.tell() == start_pos


if __name__ == "__main__":
    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
