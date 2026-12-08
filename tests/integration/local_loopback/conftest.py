"""Fixtures for local loopback behavioral integration tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.integration.local_loopback._servers import BehaviorLoopbackServer


if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.integration.conftest import P384CertBundle


@pytest.fixture(scope="module")
def _shared_behavior_server(
    p384_certs: P384CertBundle,
) -> Generator[BehaviorLoopbackServer, None, None]:
    server = BehaviorLoopbackServer(p384_certs)
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture
def behavior_server(
    _shared_behavior_server: BehaviorLoopbackServer,
) -> BehaviorLoopbackServer:
    """Provide a clean-state ECDSA P-384 HTTPS loopback server per test."""
    _shared_behavior_server.state.reset()
    return _shared_behavior_server
