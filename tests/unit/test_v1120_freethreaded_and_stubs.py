"""Unit tests for v1.12.0 free-threaded 3.14t locking, Client parity, and decoupled .pyi stubs."""

from __future__ import annotations

import ast
import builtins
import ssl
import threading
import warnings
from pathlib import Path
from typing import Any

import pytest

import mailgun
from mailgun.client import AsyncClient, Client
from mailgun.config import RetryPolicy
from scripts.check_stubs import check_or_write_stubs
from tests.conftest import requires_httpx2


REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_DIR = REPO_ROOT / "mailgun"
_THREAD_COUNT = 16


def test_httpx_compat_lazy_rlock_16_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify get_httpx2() is thread-safe under 16-thread Barrier contention."""
    compat = mailgun._httpx_compat
    assert hasattr(compat, "_httpx2_lock")
    assert hasattr(compat, "_httpx2_cache")
    assert isinstance(compat._httpx2_cache, list)

    monkeypatch.setattr(compat, "_httpx2_cache", [])
    barrier = threading.Barrier(_THREAD_COUNT)
    results: list[Any] = []
    errors: list[BaseException] = []
    results_lock = threading.Lock()

    def worker() -> None:
        try:
            barrier.wait(timeout=5.0)
            mod = compat.get_httpx2()
            with results_lock:
                results.append(mod)
        except BaseException as exc:
            with results_lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(_THREAD_COUNT)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)

    assert not errors
    assert len(results) == _THREAD_COUNT
    first = results[0]
    assert all(item is first for item in results)
    assert len(compat._httpx2_cache) == 1


def test_require_httpx2_raises_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify require_httpx2() raises actionable ImportError when httpx2 is absent."""
    compat = mailgun._httpx_compat
    monkeypatch.setattr(compat, "_httpx2_cache", [])
    real_import = builtins.__import__

    def fake_import(
        name: str,
        globals: Any = None,
        locals: Any = None,
        fromlist: Any = (),
        level: int = 0,
    ) -> Any:
        if name == "httpx2" or name.startswith("httpx2."):
            raise ImportError("No module named 'httpx2'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ImportError, match=r"mailgun\[async\]"):
        compat.require_httpx2()


def test_init_lazy_attr_rlock_and_exports_16_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify PEP 562 __getattr__ is RLock-guarded and exposes expected lazy symbols."""
    assert hasattr(mailgun, "_lazy_attr_lock")
    assert "_httpx_compat" in mailgun._LAZY_SUBMODULES
    assert "_version" in mailgun._LAZY_SUBMODULES
    assert "WebhookEvent" in mailgun.__all__
    assert "parse_webhook_batch" in mailgun.__all__
    assert "WebhookEvent" in mailgun._LAZY_EXPORTS
    assert "parse_webhook_batch" in mailgun._LAZY_EXPORTS

    if hasattr(mailgun.webhooks, "WebhookEvent"):
        assert mailgun.WebhookEvent is mailgun.webhooks.WebhookEvent
    if hasattr(mailgun.webhooks, "parse_webhook_batch"):
        assert mailgun.parse_webhook_batch is mailgun.webhooks.parse_webhook_batch

    monkeypatch.delitem(mailgun.__dict__, "MailgunMessageBuilder", raising=False)
    monkeypatch.delitem(mailgun.__dict__, "_httpx_compat", raising=False)

    barrier = threading.Barrier(_THREAD_COUNT)
    builders: list[Any] = []
    compats: list[Any] = []
    errors: list[BaseException] = []
    collect_lock = threading.Lock()

    def worker() -> None:
        try:
            barrier.wait(timeout=5.0)
            builder = mailgun.MailgunMessageBuilder
            compat = mailgun._httpx_compat
            with collect_lock:
                builders.append(builder)
                compats.append(compat)
        except BaseException as exc:
            with collect_lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(_THREAD_COUNT)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)

    assert not errors
    assert len(builders) == _THREAD_COUNT
    assert all(b is builders[0] for b in builders)
    assert all(c is compats[0] for c in compats)


def test_client_bool_timeout_raises_type_error_without_deprecation_warning() -> None:
    """Verify timeout=True raises TypeError without emitting DeprecationWarning."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(TypeError):
            Client(("api", "key-test"), timeout=True, warn_unclosed=False)

    dep_warnings = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert dep_warnings == []


def test_client_effective_tls_context_and_concurrent_endpoint_cache() -> None:
    """Verify Client._build_resilient_session uses _effective_tls_context and caches endpoints thread-safely."""
    custom_ctx = ssl.create_default_context()
    policy = RetryPolicy(max_retries=2)
    client = Client(
        ("api", "key-test"),
        ssl_context=custom_ctx,
        retry_policy=policy,
        warn_unclosed=False,
    )
    try:
        assert client._effective_tls_context() is custom_ctx
        https_adapter = client._session.get_adapter("https://api.mailgun.net")  # type: ignore[union-attr]
        assert getattr(https_adapter, "_ssl_context", None) is custom_ctx

        barrier = threading.Barrier(_THREAD_COUNT)
        endpoints: list[Any] = []
        errors: list[BaseException] = []
        collect_lock = threading.Lock()

        def worker() -> None:
            try:
                barrier.wait(timeout=5.0)
                ep = client.domains
                with collect_lock:
                    endpoints.append(ep)
            except BaseException as exc:
                with collect_lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(_THREAD_COUNT)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        assert not errors
        assert len(endpoints) == _THREAD_COUNT
        assert all(ep is endpoints[0] for ep in endpoints)
        assert endpoints[0].retry_policy is policy
    finally:
        client.close()


@requires_httpx2
def test_async_client_concurrent_endpoint_cache() -> None:
    """Verify AsyncClient endpoint resolution is thread-safe under 16-thread contention."""
    policy = RetryPolicy(max_retries=1)
    client = AsyncClient(("api", "key-test"), retry_policy=policy, warn_unclosed=False)
    barrier = threading.Barrier(_THREAD_COUNT)
    endpoints: list[Any] = []
    errors: list[BaseException] = []
    collect_lock = threading.Lock()

    def worker() -> None:
        try:
            barrier.wait(timeout=5.0)
            ep = client.domains
            with collect_lock:
                endpoints.append(ep)
        except BaseException as exc:
            with collect_lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(_THREAD_COUNT)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)

    assert not errors
    assert len(endpoints) == _THREAD_COUNT
    assert all(ep is endpoints[0] for ep in endpoints)
    assert endpoints[0].retry_policy is policy


def test_pyi_stubs_decoupled_from_httpx2_and_synchronized() -> None:
    """Assert .pyi stubs exist (including __init__.pyi), have zero httpx2 imports, and have no drift."""
    stub_files = [
        PACKAGE_DIR / "__init__.pyi",
        PACKAGE_DIR / "client.pyi",
        PACKAGE_DIR / "endpoints.pyi",
    ]
    for stub_path in stub_files:
        assert stub_path.is_file(), f"Missing stub file: {stub_path}"
        tree = ast.parse(stub_path.read_text(encoding="utf-8"), filename=str(stub_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "httpx2" not in alias.name, f"Forbidden httpx2 import in {stub_path}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert "httpx2" not in mod, f"Forbidden httpx2 from-import in {stub_path}"
            elif isinstance(node, ast.Name):
                assert node.id not in {"httpx2", "_httpx2_mod"}, (
                    f"Forbidden httpx2 reference {node.id!r} in {stub_path}"
                )

    assert check_or_write_stubs(PACKAGE_DIR, write=False) == []
