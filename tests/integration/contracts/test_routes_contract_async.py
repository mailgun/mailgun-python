"""Asynchronous 265-path / 411-operation OpenAPI loopback HTTPS contract tests."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from mailgun.client import AsyncClient
from mailgun.config import RetryPolicy
from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard


if TYPE_CHECKING:
    from tests.integration.contracts._server import LoopbackContractServer


_MANIFEST_PATH = (
    Path(__file__).resolve().parents[1] / "fixtures" / "openapi_operations_manifest.json"
)
_MANIFEST = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
_OPERATIONS: list[dict[str, Any]] = _MANIFEST["operations"]
_EXPECTED_AUTH = "Basic " + base64.b64encode(b"api:contract-test-key").decode("ascii")

_METHOD_MAP = {
    "GET": "get",
    "POST": "create",
    "PUT": "put",
    "PATCH": "patch",
    "DELETE": "delete",
}


def _op_id(op: dict[str, Any]) -> str:
    return f"{op['method']}:{op['path_template']}"


@pytest.mark.parametrize("operation", _OPERATIONS, ids=[_op_id(op) for op in _OPERATIONS])
async def test_async_openapi_operation_contract(
    contract_server: LoopbackContractServer,
    operation: dict[str, Any],
) -> None:
    """Execute each of the 411 OpenAPI operations through AsyncClient over P-384 HTTPS."""
    contract_server.state.clear()
    no_retry = RetryPolicy(max_retries=0)

    async with AsyncClient(
        auth=("api", "contract-test-key"),
        api_url=contract_server.base_url,
        client_kwargs={"verify": contract_server.ca_pem},
        retry_policy=no_retry,
    ) as client:
        endpoint = getattr(client, operation["route_key"])
        kwargs: dict[str, Any] = dict(operation.get("call_kwargs") or {})
        if operation.get("domain") is not None:
            kwargs["domain"] = operation["domain"]
        elif operation["route_key"].startswith("domains"):
            kwargs.setdefault(
                "domain",
                kwargs.get("name") or kwargs.get("authority_name") or "example.com",
            )
        if operation["method"] in {"POST", "PUT", "PATCH"} and "data" not in kwargs:
            kwargs["data"] = {"contract": "ok"}

        if operation["method"] == "OPTIONS":
            resp = await endpoint.api_call(
                endpoint._auth,
                "OPTIONS",
                endpoint._url,
                headers=endpoint.headers,
                **kwargs,
            )
        else:
            action = getattr(endpoint, _METHOD_MAP[operation["method"]])
            resp = await action(**kwargs)

    assert resp.status_code == 200
    assert resp.json()["message"] == "ok"

    recorded = contract_server.state.snapshot()
    assert len(recorded) == 1
    req = recorded[0]
    assert req.method == operation["method"]
    assert req.path.startswith("/v")
    assert len(req.path) > 3
    if operation["route_key"] in {"users", "users_me"}:
        assert req.path == operation["expected_path"]
    assert req.authorization == _EXPECTED_AUTH
    assert req.user_agent.startswith("mailgun-api-python/")


@pytest.mark.parametrize("status_code", [400, 401, 404, 429, 503])
async def test_async_contract_error_status_mapping(
    contract_server: LoopbackContractServer,
    status_code: int,
) -> None:
    """Verify async HTTP 400/401/404/429/503 responses and stream() ApiError mapping."""
    contract_server.state.clear()
    tls_ctx = SecurityGuard.create_tls_context(ca_bundle=contract_server.ca_pem)
    no_retry = RetryPolicy(max_retries=0)

    async with AsyncClient(
        auth=("api", "contract-test-key"),
        api_url=contract_server.base_url,
        ssl_context=tls_ctx,
        retry_policy=no_retry,
    ) as client:
        resp = await client.domainlist.get(headers={"X-Contract-Scenario": str(status_code)})
        assert resp.status_code == status_code
        assert resp.json()["status"] == status_code

        with pytest.raises(ApiError):
            async for _ in client.domainlist.stream(
                headers={"X-Contract-Scenario": str(status_code)},
            ):
                pass


async def test_async_contract_rejects_untrusted_ca(
    contract_server: LoopbackContractServer,
) -> None:
    """Verify AsyncClient rejects a loopback server signed by an untrusted CA."""
    no_retry = RetryPolicy(max_retries=0)

    async with AsyncClient(
        auth=("api", "contract-test-key"),
        api_url=contract_server.base_url,
        client_kwargs={"verify": contract_server.wrong_ca_pem},
        retry_policy=no_retry,
    ) as client:
        with pytest.raises(ApiError):
            await client.domainlist.get()
