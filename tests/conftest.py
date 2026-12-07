import asyncio
import importlib.util
import inspect
import time
from unittest.mock import AsyncMock
from urllib.parse import urlparse

import pytest

from mailgun._httpx_compat import HAS_HTTPX2


requires_httpx2 = pytest.mark.skipif(
    not HAS_HTTPX2,
    reason="requires mailgun[async] (httpx2)",
)


if importlib.util.find_spec("pytest_asyncio") is None:

    def pytest_configure(config: pytest.Config) -> None:
        config.addinivalue_line("markers", "asyncio: mark test as asynchronous.")

    @pytest.hookimpl(tryfirst=True)
    def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> bool | None:
        if inspect.iscoroutinefunction(pyfuncitem.obj):
            funcargs = pyfuncitem.funcargs
            testargs = {arg: funcargs[arg] for arg in pyfuncitem._fixtureinfo.argnames}
            asyncio.run(pyfuncitem.obj(**testargs))
            return True
        return None


BASE_URL_V1: str = "https://api.mailgun.net/v1"
BASE_URL_V2: str = "https://api.mailgun.net/v2"
BASE_URL_V3: str = "https://api.mailgun.net/v3"
BASE_URL_V4: str = "https://api.mailgun.net/v4"
BASE_URL_V5: str = "https://api.mailgun.net/v5"
TEST_123: str = "test-123"
TEST_DOMAIN: str = "example.com"
TEST_EMAIL: str = "user%40example.com"


def parse_domain_name(result: str) -> str:
    path = urlparse(result).path
    parts = [p for p in path.split("/") if p]

    if len(parts) >= 2:
        return parts[1]
    return parts[-1]


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-skipped",
        action="store_true",
        default=False,
        help="run skipped tests",
    )


def pytest_collection_modifyitems(
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    if config.getoption("--run-skipped"):
        for item in items:
            for marker in list(item.iter_markers()):
                if marker.name in {"skip", "skipif"}:
                    item.own_markers.remove(marker)


@pytest.fixture(autouse=True)
def bypass_retry_delays(monkeypatch: pytest.MonkeyPatch) -> None:
    """Automatically speeds up test execution by blocking the actual delays
    from 'time.sleep' and 'asyncio.sleep' triggered by our 'RetryPolicy'.
    """
    monkeypatch.setattr(time, "sleep", lambda delay: None)

    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
