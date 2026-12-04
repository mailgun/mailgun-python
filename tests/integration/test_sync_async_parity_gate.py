"""AST gate enforcing 1:1 synchronous and asynchronous integration test parity."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest


_INTEGRATION_ROOT = Path(__file__).resolve().parent

_SYNC_ASYNC_PAIRS = [
    (
        _INTEGRATION_ROOT / "contracts" / "test_routes_contract_sync.py",
        _INTEGRATION_ROOT / "contracts" / "test_routes_contract_async.py",
    ),
    (
        _INTEGRATION_ROOT / "local_loopback" / "test_transport_and_config_sync.py",
        _INTEGRATION_ROOT / "local_loopback" / "test_transport_and_config_async.py",
    ),
    (
        _INTEGRATION_ROOT / "local_loopback" / "test_webhooks_and_mock_sync.py",
        _INTEGRATION_ROOT / "local_loopback" / "test_webhooks_and_mock_async.py",
    ),
]


def _normalized_test_names(path: Path, *, is_async: bool) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: list[str] = []
    expected_prefix = "test_async_" if is_async else "test_sync_"
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_",
        ):
            if is_async:
                assert isinstance(node, ast.AsyncFunctionDef), (
                    f"{path.name}:{node.name} must be async def"
                )
            else:
                assert isinstance(node, ast.FunctionDef), (
                    f"{path.name}:{node.name} must be sync def"
                )
            assert node.name.startswith(expected_prefix), (
                f"{path.name}:{node.name} must start with {expected_prefix!r}"
            )
            names.append(node.name.removeprefix(expected_prefix))
    return sorted(names)


@pytest.mark.parametrize(("sync_file", "async_file"), _SYNC_ASYNC_PAIRS)
def test_sync_async_integration_parity(sync_file: Path, async_file: Path) -> None:
    """Every sync loopback/contract test must have an exact 1:1 async counterpart."""
    sync_names = _normalized_test_names(sync_file, is_async=False)
    async_names = _normalized_test_names(async_file, is_async=True)
    assert sync_names, f"No tests found in {sync_file.name}"
    assert sync_names == async_names, (
        f"Sync/async parity mismatch between {sync_file.name} and {async_file.name}: "
        f"sync_only={set(sync_names) - set(async_names)}, "
        f"async_only={set(async_names) - set(sync_names)}"
    )
