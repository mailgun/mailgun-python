"""Fixtures for OpenAPI loopback HTTPS contract tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.integration.contracts._server import LoopbackContractServer


if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.integration.conftest import P384CertBundle


@pytest.fixture(scope="module")
def contract_server(p384_certs: P384CertBundle) -> Generator[LoopbackContractServer, None, None]:
    """Run an ephemeral ECDSA P-384 HTTPS contract server for the test module."""
    server = LoopbackContractServer(p384_certs)
    server.start()
    try:
        yield server
    finally:
        server.stop()
