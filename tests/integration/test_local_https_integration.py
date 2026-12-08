"""Local HTTPS integration tests for custom CA isolation and NSA strict PQC P-384 TLS."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from mailgun.client import AsyncClient, Client
from mailgun.config import RetryPolicy
from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard
from tests.integration.local_loopback._servers import BehaviorLoopbackServer


if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.integration.conftest import P384CertBundle


@pytest.fixture(scope="module")
def https_server(p384_certs: P384CertBundle) -> Generator[BehaviorLoopbackServer, None, None]:
    """Provide a module-scoped ECDSA P-384 HTTPS loopback server."""
    server = BehaviorLoopbackServer(p384_certs)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def test_sync_custom_ca_isolation_and_strict_pqc_p384(
    https_server: BehaviorLoopbackServer,
) -> None:
    """Sync Client succeeds with trusted P-384 CA + allow_256bit_ecc=False and rejects wrong CA."""
    https_server.state.reset()
    strict_ctx = SecurityGuard.create_tls_context(
        ca_bundle=https_server.ca_pem,
        allow_256bit_ecc=False,
    )
    wrong_ctx = SecurityGuard.create_tls_context(
        ca_bundle=https_server.wrong_ca_pem,
        allow_256bit_ecc=False,
    )
    no_retry = RetryPolicy(max_retries=0)

    with Client(
        auth=("api", "p384-test-key"),
        api_url=https_server.base_url,
        ssl_context=strict_ctx,
        retry_policy=no_retry,
    ) as client:
        resp = client.domainlist.get()
        assert resp.status_code == 200

    observed = https_server.state.snapshot()
    assert len(observed) == 1
    assert observed[0].tls_version in {"TLSv1.2", "TLSv1.3"}

    with (
        Client(
            auth=("api", "p384-test-key"),
            api_url=https_server.base_url,
            ssl_context=wrong_ctx,
            retry_policy=no_retry,
        ) as bad_client,
        pytest.raises(ApiError),
    ):
        bad_client.domainlist.get()


async def test_async_custom_ca_isolation_and_strict_pqc_p384(
    https_server: BehaviorLoopbackServer,
) -> None:
    """AsyncClient succeeds with trusted P-384 CA + allow_256bit_ecc=False and rejects wrong CA."""
    https_server.state.reset()
    strict_ctx = SecurityGuard.create_tls_context(
        ca_bundle=https_server.ca_pem,
        allow_256bit_ecc=False,
    )
    wrong_ctx = SecurityGuard.create_tls_context(
        ca_bundle=https_server.wrong_ca_pem,
        allow_256bit_ecc=False,
    )
    no_retry = RetryPolicy(max_retries=0)

    async with AsyncClient(
        auth=("api", "p384-test-key"),
        api_url=https_server.base_url,
        ssl_context=strict_ctx,
        retry_policy=no_retry,
    ) as client:
        resp = await client.domainlist.get()
        assert resp.status_code == 200

    observed = https_server.state.snapshot()
    assert len(observed) == 1
    assert observed[0].tls_version in {"TLSv1.2", "TLSv1.3"}

    async with AsyncClient(
        auth=("api", "p384-test-key"),
        api_url=https_server.base_url,
        ssl_context=wrong_ctx,
        retry_policy=no_retry,
    ) as bad_client:
        with pytest.raises(ApiError):
            await bad_client.domainlist.get()
