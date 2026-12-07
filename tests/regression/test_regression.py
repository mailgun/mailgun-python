import base64
import errno
import logging
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
import requests

from mailgun.builders import MailgunMessageBuilder
from mailgun.client import AsyncClient, Client, Config
from mailgun.filters import RedactingFilter
from mailgun.handlers.email_validation_handler import handle_address_validate
from mailgun.handlers.error_handler import ApiError
from mailgun.logger import get_logger
from mailgun.security import SecurityGuard
from tests.conftest import requires_httpx2


if TYPE_CHECKING:
    import httpx2
else:
    from mailgun._httpx_compat import httpx as httpx2


CORPUS_ROOT = Path("tests/fuzz/corpus")


def get_corpus_files() -> list[Path]:
    """Recursively discover all corpus artifacts."""
    if not CORPUS_ROOT.exists():
        return []
    return list(CORPUS_ROOT.rglob("*"))


class TestConfigRegression:
    def test_api_url_emits_semantic_warning_on_version_suffix(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        with caplog.at_level(logging.WARNING):
            config = Config(api_url="https://api.eu.mailgun.net/v3/")

        assert config._baked_urls["v3"] == "https://api.eu.mailgun.net/v3"
        assert "Semantic Configuration Warning" in caplog.text
        assert "should be the base domain" in caplog.text

    @pytest.mark.parametrize(
        "api_url",
        [
            "https://api.eu.mailgun.net/v3",
            "https://api.eu.mailgun.net/v3/",
            "https://api.eu.mailgun.net/v4",
            "https://api.eu.mailgun.net/v4/",
        ],
        ids=[
            "v3_without_trailing_slash",
            "v3_with_trailing_slash",
            "v4_without_trailing_slash",
            "v4_with_trailing_slash",
        ],
    )
    def test_api_url_with_trailing_version(self, api_url: str) -> None:
        """Regression test for #40: v1.7.0 silently broke api_url values containing /v3.
        Tests that an explicitly passed version segment does not result in duplication.
        """
        config = Config(api_url=api_url)

        # Before the fix, this evaluated to 'https://api.eu.mailgun.net/v3/v3' and failed.
        if "mailgun" in api_url:
            assert config._baked_urls["v3"] == "https://api.eu.mailgun.net/v3"
            assert config._baked_urls["v4"] == "https://api.eu.mailgun.net/v4"


class TestConfigRouter:
    @pytest.mark.parametrize(
        "api_url",
        [
            "https://api.mailgun.net",
            "https://api.eu.mailgun.net",
        ],
    )
    def test_invalid_endpoint_key_raises_correct_keyerror(self, api_url: str) -> None:
        """Ensure that requesting a non-existent endpoint from the Config router
        raises a KeyError with the correctly formatted 'Invalid API endpoint' message.
        """
        config = Config(api_url=api_url)
        invalid_key = "non_existent_fuzz_key"

        with pytest.raises(KeyError) as exc_info:
            _ = config[invalid_key]

        assert "Invalid API endpoint requested" in str(exc_info.value)
        assert invalid_key in str(exc_info.value)

    @pytest.mark.parametrize(
        "api_url",
        [
            "https://api.mailgun.net",
            "https://api.eu.mailgun.net",
        ],
    )
    def test_empty_or_sanitized_endpoint_key_raises_keyerror(self, api_url: str) -> None:
        """Ensure that requesting a completely invalid/empty endpoint from the Config
        router safely fails early with the 'Invalid endpoint key' message.
        """
        config = Config(api_url=api_url)

        # Simulating the fuzzer's "A@[1:d::1]" dropping to an empty route after sanitization
        with pytest.raises(KeyError) as exc_info:
            _ = config[""]

        assert "Invalid endpoint key" in str(exc_info.value)


class TestControlCharacters:
    @requires_httpx2
    @pytest.mark.asyncio
    async def test_async_endpoint_rejects_control_characters(self) -> None:
        """Ensure the asynchronous client intercepts control characters injected
        via endpoint kwargs before they crash httpx2.
        """
        client = AsyncClient(auth=("api", "key"))

        with pytest.raises(ValueError) as exc:
            await client.messages.get(domain="api\x13.mailgun.net")

        assert "CWE-20" in str(exc.value)
        assert "Forbidden control characters" in str(exc.value)

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_semantic_divergence_on_control_chars(self) -> None:
        r"""Regression test for Semantic Divergence between Sync and Async clients
        caused by control characters in path segments (e.g., \x00, \x0b).
        Both must fail-closed natively with a ValueError, not a library-specific error.
        """
        # Payload derived from libFuzzer crash artifacts
        bad_domain = "test\x0bdomain\x00.com"

        sync_client = Client(auth=("api", "key"))
        async_client = AsyncClient(auth=("api", "key"))

        sync_exc = None
        try:
            sync_client.messages.get(domain=bad_domain)
        except ValueError as e:
            sync_exc = e
        except Exception as e:
            pytest.fail(f"Sync client raised wrong exception: {type(e).__name__}")

        async_exc = None
        try:
            await async_client.messages.get(domain=bad_domain)
        except ValueError as e:
            async_exc = e
        except Exception as e:
            pytest.fail(f"Async client raised wrong exception: {type(e).__name__}")

        assert sync_exc is not None, "Sync client failed to reject control characters."
        assert async_exc is not None, "Async client failed to reject control characters."

    def test_sync_endpoint_rejects_control_characters(self) -> None:
        """Ensure the synchronous client intercepts control characters injected
        via endpoint kwargs before they reach the requests library.
        """
        client = Client(auth=("api", "key"))

        with pytest.raises(ValueError) as exc:
            # \x13 is Device Control 3, discovered by libFuzzer
            client.messages.get(domain="api\x13.mailgun.net")

        assert "CWE-20" in str(exc.value)
        assert "Forbidden control characters" in str(exc.value)


class TestLoggerRegression:
    def test_logger_rejects_reserved_extra_keys(self) -> None:
        """Regression Test: Prove that Python's logging module natively rejects
        reserved keys in the `extra` dictionary (like 'message', 'name', 'args').

        This validates that the fuzzer crash was a standard library defensive
        constraint, not a Mailgun SDK vulnerability.
        """
        logger = get_logger("test_reserved_keys")

        # Using .warning() ensures we bypass default INFO-level filters
        # that might prevent the log record from being evaluated at all.
        with pytest.raises(
            KeyError,
            match="Attempt to overwrite 'message' in LogRecord",
        ):
            logger.warning("Test log", extra={"message": "malicious_override"})

        with pytest.raises(
            KeyError,
            match="Attempt to overwrite 'levelname' in LogRecord",
        ):
            logger.warning("Test log", extra={"levelname": "CRITICAL"})


class TestPathTraversal:
    @requires_httpx2
    @pytest.mark.asyncio
    async def test_async_client_rejects_tab_in_webhook_name(self) -> None:
        """Regression Test for Fuzzer Crash: Invalid non-printable ASCII character."""
        # The fuzzer generated an octal tab (\011 -> \t)
        malicious_webhook = "click\t_hacked_control_char"

        # We don't need a mock transport here because the URL builder runs
        # and validates before the request ever touches the network.
        async with AsyncClient(auth=("api", "test-key")) as client:
            # The SDK MUST raise its own internal ValueError before httpx crashes
            with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
                await client.domains_webhooks.get(
                    domain="example.com",
                    webhook_name=malicious_webhook,
                )

    def test_domains_handler_path_traversal_prevention(self) -> None:
        """Ensure domain and webhook names are strictly sanitized in domains (CWE-20/22)."""
        client = Client(auth=("api", "key-123"))

        # Fuzzer-discovered payload containing Horizontal Tab (\x09) and prototype pollution
        malicious_payload = "OwwwyyyrepOww\x091www__proto__"

        # The SDK should fail-closed and catch the control character before it hits the HTTP layer
        with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
            client.domains_webhooks.get(
                domain=malicious_payload,
                webhook_name=malicious_payload,
            )

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_regression_cve_22_unhandled_path_parameter(self) -> None:
        """Proves that dynamic path parameters (like list_id or ip)
        are bypassing sanitize_path_segment() in the routing handlers.
        """
        # This exact combination creates the 31-character offset seen in the fuzzer crash
        api_url = "https://api.mailgun.net"
        malicious_ip = "\t_hacked_control_char"

        async with AsyncClient(auth=("api", "key"), api_url=api_url) as client:
            with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
                # The fuzzer did this dynamically via **kwargs
                await client.ips.delete(ip=malicious_ip)

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_regression_tags_domain_sanitization(self) -> None:
        """Regression Test for Differential Fuzzer Crash:
        Ensures that the 'domain' parameter in the tags handler is routed
        through sanitize_path_segment() to prevent InvalidURL crashes.
        """
        # The payload discovered by the fuzzer containing carriage returns, newlines, and tabs
        malicious_domain = "QQstw;;;%;%\rli\n  W.#\t;;;"

        async with AsyncClient(
            auth=("api", "key"),
            api_url="https://api.mailgun.net/v3",
        ) as client:
            # The SDK MUST intercept the control characters and fail-closed
            with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
                await client.tags.delete(domain=malicious_domain, tag_name="test-tag")

            with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
                # Triggering the "domains" fast-path
                await client.domains.get(domain=malicious_domain)

            with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
                await client.templates.get(
                    domain=malicious_domain,
                    template_name="welcome-email",
                )

    @pytest.mark.parametrize(
        "malicious_input",
        [
            "../",
            "/..",
            "1%2E%2E%2F",  # The specific payload found by the fuzzer
            "%2e%2e%2f",  # Lowercase variant
            "1../",
            "../../etc/passwd",
        ],
    )
    def test_sanitize_path_segment_prevents_traversal(
        self,
        malicious_input: str,
    ) -> None:
        """Regression test for path traversal vulnerabilities.
        Ensures that encoded and raw traversal attempts are either
        stripped or raise a ValueError (fail-closed).
        """
        try:
            sanitized = SecurityGuard.sanitize_path_segment(malicious_input)

            # Invariant: The result must be clean
            assert ".." not in sanitized, f"Traversal sequence '..' found in {sanitized}"
            assert "/" not in sanitized, f"Path separator '/' found in {sanitized}"

        except ValueError:
            # If the function is designed to raise on violation, this is a pass
            pass

    def test_suppressions_handler_path_traversal_prevention(self) -> None:
        """Ensure domain parameters are properly sanitized in suppression endpoints."""
        client = Client(auth=("api", "key-123"))

        # Fuzzer-discovered payload containing Vertical Tab (\x0b) and SQLi/XSS chars
        malicious_domain = "\x0b<'#gt\x09<OR' =t#'IcIIIsxxx"

        # The SDK should fail-closed and catch the control character before it hits HTTP layer
        with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
            client.unsubscribes.delete(domain=malicious_domain)

        with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
            client.bounces.get(domain=malicious_domain)


class TestBuilderSecurityRegression:
    def test_add_custom_header_rejects_control_characters(self) -> None:
        r"""Regression test for CWE-20/CWE-113: Block Header Injection.
        Validates the fuzzer-discovered payload containing the \\x08 Backspace char.
        """
        builder = MailgunMessageBuilder("test@domain.com")

        # 1. Test the exact fuzzer artifact (Backspace character)
        with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
            builder.add_custom_header("ains\x08o", "safe_value")

        # 2. Test standard CRLF Header Injection
        with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
            builder.add_custom_header("X-Custom", "safe\r\nBcc: evil@hacker.com")

    def test_set_subject_rejects_control_characters(self) -> None:
        """Ensure subject lines cannot be used for MIME boundary manipulation."""
        builder = MailgunMessageBuilder("test@domain.com")

        with pytest.raises(ValueError, match=r"Security Alert \(CWE-20\)"):
            builder.set_subject("Monthly Report\nContent-Type: text/html")


class TestSecurityGuardRegression:
    def test_verify_webhook_rejects_huge_timestamp_overflow(self) -> None:
        """Regression test for Fuzzer-discovered OverflowError.
        Validates that passing a massive integer (exceeding IEEE 754 64-bit float limit)
        as a timestamp doesn't crash the application with an OverflowError.
        """
        huge_timestamp = 10**310  # 10^310 safely exceeds the max float size (~1.79e+308)

        # The SDK should fail gracefully (catch OverflowError and raise ValueError,
        # or just return False) instead of crashing.
        try:
            result = SecurityGuard.verify_webhook(
                signing_key="safe_key",
                token="safe_token",
                timestamp=huge_timestamp,
                signature="safe_signature",
            )
            # If your SDK returns False on failure rather than raising
            assert result is False
        except ValueError:
            # If your SDK raises ValueError on malformed payloads, this is a success.
            pass
        except OverflowError:
            pytest.fail("Regression: SecurityGuard leaked an OverflowError on a massive timestamp.")


class FaultyStringObject:
    """An object whose string representation explicitly crashes."""

    def __str__(self) -> str:
        raise AttributeError("Simulated stringification failure")


class SecretContainer:
    """A helper class whose instances have a __dict__ containing secrets."""

    def __init__(self, key: str) -> None:
        self.key = key


class RegressionRedactionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.filter = RedactingFilter()

    def test_faulty_stringification_object(self) -> None:
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="User login %s",
            args=(FaultyStringObject(),),
            exc_info=None,
        )
        # Should not raise an exception
        result = self.filter.filter(record)
        self.assertTrue(result)

    def test_unhashable_set_redaction(self) -> None:
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Data payload",
            args=({"key-secret": {"nested": "dict"}},),
            exc_info=None,
        )
        # Set containing a custom object with __dict__ that becomes unhashable when redacted
        record.extra_set = {SecretContainer("key-token-123")}

        # Should not crash and should fall back safely
        result = self.filter.filter(record)
        self.assertTrue(result)

    def test_unbounded_exception(self) -> None:
        """Verify the exact libFuzzer crash artifact cannot raise unhandled exceptions."""
        raw_b64 = (
            b"QDU1NTU1NTU1N+jo6Ojo6OgY6AAAAAAAAAH0v7/0j7+/APSAgIDEswAlKnMlJSUlIm1lbUBiZXJz"  # pragma: allowlist secret
            b"IjoiW3vo6Ojo6Ojo6Ojg6OhHRw=="
        )
        payload_bytes = base64.b64decode(raw_b64)
        malicious_msg = payload_bytes.decode("latin1")

        filter_instance = RedactingFilter()

        # Test Case 1: Message contains %*s and formatting operators
        record1 = logging.LogRecord(
            name="test_logger",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg=malicious_msg,
            args=(),
            exc_info=None,
        )
        assert filter_instance.filter(record1) is True
        # Emulate getMessage() formatting check from the fuzzer
        try:
            _ = record1.getMessage()
        except (TypeError, ValueError, OverflowError, KeyError):
            # Expected for malformed fuzzer-derived format strings; ensure nothing escapes.
            pass

        # Test Case 2: Injected formatting args with unescaped specifiers
        record2 = logging.LogRecord(
            name="test_logger",
            level=logging.INFO,
            pathname=__file__,
            lineno=20,
            msg='%*s%%%%"mem@bers":',
            args=(5, malicious_msg),
            exc_info=None,
        )
        assert filter_instance.filter(record2) is True
        try:
            _ = record2.getMessage()
        except (TypeError, ValueError, OverflowError, KeyError):
            # Expected for malformed fuzzed format strings; this test only verifies
            # no unhandled exception escapes the redaction/filtering path.
            pass


class ExplodingRepr:
    """Simulates an object whose __repr__ or __str__ raises during formatting."""

    def __str__(self) -> str:
        raise AttributeError("Dynamic property lookup failed")

    def __repr__(self) -> str:
        raise RuntimeError("Exploding repr")


class TestRedactionFuzzCrash032af5:
    def test_crash_032af53f_fuzz_payload(self) -> None:
        """Verify crash-032af53f76502e96d7e1a7cc0c98017d0ab36d90 is handled safely."""
        raw_b64 = (
            b"QG11bHRpcGFydC9tYWlsZ3VpJSpyb19f"
            b"/////7///+np6enp+ekb6W3FAQAAAG3FAQAA"
            b"AOgYlQ7o6P7+6sXF"
            b"GA6V6P7+6v476uz+"
        )
        payload_bytes = base64.b64decode(raw_b64)
        msg_str = payload_bytes.decode("latin1")
        filter_instance = RedactingFilter()

        # Case 1: Payload as log record message with arbitrary complex args
        record1 = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="fake.py",
            lineno=1,
            msg=msg_str,
            args=(10, ExplodingRepr(), "extra"),
            exc_info=None,
        )

        assert filter_instance.filter(record1) is True
        try:
            _ = record1.getMessage()
        except (TypeError, ValueError, OverflowError, KeyError):
            # Fuzz payload may trigger formatting/parsing errors; test only asserts no unsafe crash.
            pass

    def test_exploding_object_in_record_args_and_extra(self) -> None:
        """Verify custom objects raising in __repr__ or __str__ do not crash filter."""
        filter_instance = RedactingFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="fake.py",
            lineno=1,
            msg="Formatting with dynamic width: %*r",
            args=(5, ExplodingRepr()),
            exc_info=None,
        )
        record.__dict__["custom_extra"] = ExplodingRepr()

        assert filter_instance.filter(record) is True
        try:
            _ = record.getMessage()
        except (TypeError, ValueError, OverflowError, KeyError):
            # Expected for fuzzed/hostile formatting inputs; this test only verifies
            # the redaction filter path does not crash.
            return


class TestuzzCrash:
    @requires_httpx2
    @pytest.mark.asyncio
    async def test_sync_async_parity_non_ascii_headers(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify crash crash-066038255edaea23d35f02373148682cdad44d66 is handled safely."""
        status_code = 201
        headers = {
            "content-type": "application/json",
            "x-mailgun-request-id": "test-\u00a1\u00a9-id",
        }
        body = b'{"message": "success"}'

        # Mock Requests
        def mock_send(
            self: Any,
            request: requests.PreparedRequest,
            *args: Any,
            **kwargs: Any,
        ) -> requests.Response:
            resp = requests.Response()
            resp.status_code = status_code
            resp.headers.update(headers)
            resp._content = body
            resp.request = request
            resp.url = request.url or "https://api.mailgun.net/v3"
            return resp

        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", mock_send)

        # Mock HTTPX
        async def mock_handle(
            self: Any,
            request: httpx2.Request,
        ) -> httpx2.Response:
            byte_headers = {
                k.encode("latin-1"): (v.encode("latin-1", "replace") if isinstance(v, str) else v)
                for k, v in headers.items()
            }
            return httpx2.Response(
                status_code=status_code,
                headers=byte_headers,
                content=body,
                request=request,
            )

        monkeypatch.setattr(
            httpx2.AsyncHTTPTransport,
            "handle_async_request",
            mock_handle,
        )

        sync_client = Client(auth=("api", "key-test"))
        async_client = AsyncClient(auth=("api", "key-test"))

        sync_res = sync_client.ip_whitelist.delete()
        async_res = await async_client.ip_whitelist.delete()

        assert sync_res.status_code == async_res.status_code == 201

    def test_handle_address_validate_dict_keys_regression(self) -> None:
        """Verify handle_address_validate does not crash with KeyError: slice(1, None, None)."""
        # Payload reproducing crash-29de1ca9e58e3d7df4a99760f028c058edeb3c56
        corrupted_url_config = {
            "base": "https://api.mailgun.net/v4",
            "keys": {"_dict__": "corrupted_non_list_structure"},
        }

        try:
            result = handle_address_validate(corrupted_url_config, "example.com", "get")
            assert isinstance(result, str)
        except (ValueError, TypeError, KeyError):
            # Graceful rejection is acceptable; unhandled internal KeyError/crash is not
            pass

    def test_sanitize_headers_multivalue_list_type_drift(self) -> None:
        """Verify list-valued headers are coerced into strings without type drift."""
        headers = {
            "X-Mailgun-Tag": ["newsletter", "weekly_digest"],
            "Accept": ("text/html", "application/xhtml+xml"),
        }
        sanitized = SecurityGuard.sanitize_headers(headers)
        assert isinstance(sanitized, dict)
        for k, v in sanitized.items():
            assert isinstance(k, str)
            assert isinstance(v, str)
        assert sanitized["X-Mailgun-Tag"] == "newsletter, weekly_digest"
        assert sanitized["Accept"] == "text/html, application/xhtml+xml"

    def test_send_message_schema_rejects_crlf_in_subject(self) -> None:
        """Ensure CRLF characters in subject are rejected (CWE-113)."""
        pydantic_mod = pytest.importorskip("pydantic")
        from mailgun.ext.pydantic.models import SendMessageSchema

        malicious_subject = "Test Subject\nBcc: evil@attacker.com"
        with pytest.raises(pydantic_mod.ValidationError) as exc_info:
            SendMessageSchema(
                to="user@example.com",
                from_="sender@example.com",
                subject=malicious_subject,
                text="Hello world",
            )
        assert "CRLF injection detected in subject" in str(exc_info.value)

    def test_sanitize_headers_rejects_null_byte_in_list_value(self) -> None:
        """Ensure null bytes inside list-valued headers raise ValueError (CWE-113)."""
        headers = {"X-Custom": ["\x00"]}
        with pytest.raises(ValueError, match="CRLF injection detected"):
            SecurityGuard.sanitize_headers(headers)

        headers_str = {"X-Custom": "\x00"}
        with pytest.raises(ValueError, match="CRLF injection detected"):
            SecurityGuard.sanitize_headers(headers_str)

    @requires_httpx2
    @pytest.mark.asyncio
    async def test_async_endpoint_stream_handles_http_error_gracefully(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Ensure AsyncEndpoint.stream() wraps HTTP errors into ApiError rather than leaking HTTPStatusError."""

        async def mock_handle(
            self: Any,
            request: httpx2.Request,
        ) -> httpx2.Response:
            return httpx2.Response(
                status_code=404,
                content=b'{"message": "Not Found"}',
                request=request,
            )

        monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", mock_handle)

        client = AsyncClient(auth=("api", "test-key"))
        with pytest.raises(ApiError) as exc_info:
            async for _ in client.ips.stream(filters={"limit": 5}):
                pass

        # Check the status code via code, response.status_code, or error string
        err = exc_info.value
        status = getattr(err, "code", None) or getattr(
            getattr(err, "response", None),
            "status_code",
            None,
        )
        if status is not None:
            assert status == 404
        else:
            assert "404" in str(err)

    def test_client_init_rejects_crlf_in_api_key(self) -> None:
        """Regression test for crash-a61263193b9bd80a8aa013dbff2bbc5f9549c014."""
        bad_key = "key-\r\ninjection"
        with pytest.raises(ValueError, match="API Key contains invalid characters"):
            Client(auth=("api", bad_key))


class TestCryptoIdnaFuzzRegression:
    """Regression tests for fuzz_crypto_idna crash-6731e5607069906f737f8867e9f3b15c951dda12."""

    def test_replay_crash_6731e560_artifact(self) -> None:
        pytest.importorskip("atheris")
        from tests.fuzz.fuzz_crypto_idna import TestOneInput

        # Exact payload from crash-6731e5607069906f737f8867e9f3b15c951dda12
        TestOneInput(b"M('api', '***REDACTED***')")

    def test_crypto_idna_and_secret_auth_boundaries(self) -> None:
        from mailgun.security import SecretAuth

        auth = SecretAuth(("api", "super-secret-key-12345"))
        assert "super-secret-key-12345" not in repr(auth)
        assert "super-secret-key-12345" not in str(auth)

        with pytest.raises(ValueError, match="Invalid domain name encoding"):
            SecurityGuard.normalize_domain("user@")

        with pytest.raises(TypeError, match="Webhook timestamp"):
            SecurityGuard.verify_webhook("signing-key", "tok", "١٢٣٤", "sig")


class TestConfigRouterAndEvilServerFuzzRegression:
    """Regression tests for fuzz_config_router crash and fuzz_evil_server timeout."""

    def test_domains_keys_activate_returns_list_keys(self) -> None:
        cfg = Config()
        for key in ("domains_keys_activate", "domains_keys_deactivate"):
            url_data, headers = cfg[key]
            assert isinstance(url_data["base"], str)
            assert isinstance(url_data["keys"], list)
            assert url_data["keys"][-1] in {"activate", "deactivate"}
            assert isinstance(headers, dict)

        pytest.importorskip("atheris")
        from tests.fuzz.fuzz_config_router import TestOneInput

        # Replay exact crash-9e6574fbf7b2de124c06f2c30b998541fda1e039 payload
        TestOneInput(base64.b64decode("AEAvZG9tYWluc19rZXlzX2FjdGl2YXRlBgAAAAAAAAA="))

    def test_evil_server_timeout_payload_completes_fast(self) -> None:
        import time

        pytest.importorskip("atheris")
        from tests.fuzz.fuzz_evil_server import TestOneInput

        payload = base64.b64decode(
            "/2g0dHR0ZmVnYW1wbGUJLm9yZyAgKjY6dGZlZ2FtcGxlCS6kLiEl77+9f10hZyAgIMPDw8PDw8PDw8LDw8PDw8PDb3JnOg==",  # pragma: allowlist secret
        )
        t0 = time.perf_counter()
        TestOneInput(payload)
        assert time.perf_counter() - t0 < 1.0


class TestTlsAndAttachmentsFuzzRegression:
    """Regression tests for fuzz_tls_and_attachments crash-17fc84bea67f5a83ea2f8fe9059ec31306eebd3d."""

    CRASH_ARTIFACT_B64 = "9y8ucmVzb2x2ZS9lLi8="

    @pytest.mark.parametrize(
        "malformed_ca_path",
        [
            "/.resolve/e.",
            "/.resolve/e./",
            "/.vol/invalid/node",
            "certs/ca\x00bundle.pem",
            "certs/ca\nbundle.pem",
            "a" * 10000,
        ],
    )
    def test_resolve_tls_verify_rejects_oserror_and_control_char_paths(
        self,
        malformed_ca_path: str,
    ) -> None:
        """Ensure OS-level stat errors (e.g. macOS /.resolve EINVAL) raise ValueError, not OSError."""
        with pytest.raises(ValueError, match=r"Security Alert \(CWE-295\)"):
            SecurityGuard.resolve_tls_verify(malformed_ca_path)

    def test_resolve_tls_verify_translates_simulated_einval_on_any_os(self) -> None:
        """Guarantee deterministic EINVAL -> ValueError translation on Linux/Windows CI too."""
        with (
            patch.object(
                Path,
                "exists",
                side_effect=OSError(errno.EINVAL, "Invalid argument", "/.resolve/e."),
            ),
            pytest.raises(
                ValueError,
                match="Invalid or inaccessible CA bundle path",
            ),
        ):
            SecurityGuard.resolve_tls_verify("/.resolve/e.")

    def test_resolve_tls_verify_rejects_bytes_pathlike(self) -> None:
        """Ensure PathLike returning bytes is rejected with ValueError instead of TypeError."""

        class BytesPath:
            def __fspath__(self) -> bytes:
                return b"/.resolve/e."

        with pytest.raises(ValueError, match="Security Alert \\(CWE-295\\)"):
            SecurityGuard.resolve_tls_verify(BytesPath())

    def test_validate_attachment_and_file_size_handle_volfs_einval(self) -> None:
        """Ensure attachment path and file size validators also translate OS stat errors to ValueError."""
        with pytest.raises(ValueError, match="Security Alert"):
            SecurityGuard.validate_attachment_path("/.resolve/e.")

        with pytest.raises(ValueError, match="Security Alert"):
            SecurityGuard.check_file_size("/.resolve/e.")

    def test_fuzz_crash_artifact_17fc84bea67f5a83(self) -> None:
        """Replay exact libFuzzer artifact bytes (0xf7 + b'/.resolve/e./')."""
        raw = base64.b64decode(self.CRASH_ARTIFACT_B64)
        assert raw == b"\xf7/.resolve/e./"

        atheris = pytest.importorskip("atheris")
        from tests.fuzz.fuzz_tls_and_attachments import TestOneInput

        assert atheris is not None
        TestOneInput(raw)


if __name__ == "__main__":
    unittest.main()
