#!/usr/bin/env python3
"""Fuzzer covering all 265 OpenAPI paths and 411 operations in mailgun.routes/Client."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import atheris
import requests


with atheris.instrument_imports():
    from mailgun import routes
    from mailgun.client import Client
    from mailgun.handlers.error_handler import ApiError


logging.disable(logging.CRITICAL)

_MANIFEST_PATH = (
    Path(__file__).resolve().parents[1]
    / "integration"
    / "fixtures"
    / "openapi_operations_manifest.json"
)
if _MANIFEST_PATH.exists():
    _OPERATIONS: list[dict[str, Any]] = json.loads(
        _MANIFEST_PATH.read_text(encoding="utf-8"),
    )["operations"]
else:
    _OPERATIONS = [
        {"route_key": key, "method": "GET", "domain": "example.com", "call_kwargs": {}}
        for key in list(routes.EXACT_ROUTES) + list(routes.PREFIX_ROUTES)
    ]

_METHOD_MAP = {
    "GET": "get",
    "POST": "create",
    "PUT": "put",
    "PATCH": "patch",
    "DELETE": "delete",
}


def _mock_send(
    self: requests.adapters.HTTPAdapter,
    request: requests.PreparedRequest,
    *args: Any,
    **kwargs: Any,
) -> requests.Response:
    resp = requests.Response()
    resp.status_code = 200
    resp._content = b'{"message": "openapi fuzz ok", "items": []}'
    return resp


def TestOneInput(data: bytes) -> None:
    """Fuzz 265-path OpenAPI route resolution and Client dispatch."""
    if len(data) < 8 or not _OPERATIONS:
        return

    fdp = atheris.FuzzedDataProvider(data)
    op = _OPERATIONS[fdp.ConsumeIntInRange(0, len(_OPERATIONS) - 1)]
    domain = fdp.ConsumeUnicodeNoSurrogates(24) if fdp.ConsumeBool() else op.get("domain")

    try:
        with (
            patch.object(requests.adapters.HTTPAdapter, "send", _mock_send),
            Client(auth=("api", "fuzz-key")) as client,
        ):
            endpoint = getattr(client, op["route_key"])
            kwargs: dict[str, Any] = dict(op.get("call_kwargs") or {})
            if domain is not None:
                kwargs["domain"] = domain
            if op["method"] in {"POST", "PUT", "PATCH"}:
                kwargs["data"] = {"fuzz": fdp.ConsumeUnicodeNoSurrogates(32)}

            if op["method"] == "OPTIONS":
                endpoint.api_call(
                    auth=endpoint.auth,
                    method="OPTIONS",
                    url=endpoint.url,
                    headers=endpoint.headers,
                    **kwargs,
                )
            else:
                action = getattr(endpoint, _METHOD_MAP[op["method"]])
                action(**kwargs)
    except (
        ApiError,
        AttributeError,
        KeyError,
        TypeError,
        UnicodeEncodeError,
        ValueError,
        requests.RequestException,
    ):
        # Expected validation and routing rejections on fuzzed domain/kwarg inputs.
        pass


if __name__ == "__main__":
    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
