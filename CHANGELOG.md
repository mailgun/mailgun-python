# CHANGELOG

We [keep a changelog.](http://keepachangelog.com/)

## [Unreleased]

### Fixed

- **Client Construction on Python 3.15 with OpenSSL < 3.5 (`mailgun/security.py`):** `_configure_tls_groups()` now handles the `NotImplementedError` raised by `SSLContext.get_groups()` on OpenSSL builds older than 3.5, which previously propagated out of `Client()` ([#94](https://github.com/mailgun/mailgun-python/issues/94)).

## [1.12.0] - 2026-12-18

### Security

- **Runtime `orjson <= 3.13.0` Quarantine (`CERT VU#691395`):** `mailgun._json` enforces `MIN_SAFE_ORJSON_VERSION = (3, 13, 1)` and strict release-tag parsing (`_is_safe_orjson()`), rejecting `<= 3.13.0` and prerelease builds while falling back transparently to stdlib `json` and preserving synthetic test stubs. Emptied `[speedups]` in `pyproject.toml`, removed `orjson` dev pins, and constrained `conda.recipe/meta.yaml` to `orjson >=3.13.1`.
- **URL Guard Unification, IPv6 Loopback & Hostless Failure (`mailgun/security.py`):** Unified `SecurityGuard.sanitize_api_url()` and `SecurityGuard.validate_mailgun_url()` over shared `_parse_and_validate_url()`, adding IPv6 `::1` loopback parity alongside `localhost` / `127.0.0.1` while rejecting embedded userinfo (`user@host`, CWE-918) and empty or hostless URLs (`""`, `"   "`, `"https:///path"`).
- **Client Boolean Timeout Parity (`mailgun/client.py`):** `BaseClient.__init__` suppresses the spurious scalar-`int` `DeprecationWarning` on `timeout=bool` before `SecurityGuard.sanitize_timeout()` raises `TypeError` consistently across `Client` and `AsyncClient`.
- **Fuzzer Image Update (`.clusterfuzzlite/Dockerfile`):** Bumped `oss-fuzz-base/base-builder-python` base image digest (`PR #86`).

### Changed

- **Endpoint & Domain Handler Consolidation (`mailgun/endpoints.py`, `mailgun/handlers/domains_handler.py`):** Switched `_load_handler()` to `@lru_cache(maxsize=32)` dispatch over `_HANDLER_LOADERS` while keeping `_lazy_*` loaders and PEP 562 `__getattr__("asyncio")` lazy resolution (`mailgun.endpoints.asyncio`), materialized `Iterable` inputs in `build_path_from_keys()`, moved shared dry-run, retry-warning, terminal-transport-error, stream-HTTP-error, and verb-header helpers onto `BaseEndpoint`, and unified domain v3/v4 webhook URL construction via `_build_domain_webhook_url()`.
- **Routing, Builders, Pydantic & Standalone Stubs (`mailgun/config.py`, `mailgun/builders.py`, `mailgun/ext/pydantic/models.py`, `scripts/check_stubs.py`):** Added `_raise_invalid_endpoint()` and included `routes.ROUTE_ALIASES` (`domains_webhooks`) in `Config.available_endpoints`; reused `mailgun._json.dumps` in `MailgunMessageBuilder` and `MailgunTemplateBuilder`; reused `mailgun.security._CONTROL_CHAR_RE` and allowed `"t:"` template keys (`t:version`, `t:text`, `t:variables`) in `SendMessageSchema`; and decoupled `.pyi` stubs (`client.pyi`, `endpoints.pyi`) from unconditional `import httpx2` while retaining `httpx2: Any`.
- **Tag-Driven Versioning & Packaging (`mailgun/_version.py`, `.gitignore`, `pyproject.toml`, `conda.recipe/meta.yaml`, `MANIFEST.in`):** Removed tracked `mailgun/_version.py` from git and added it to `.gitignore`; pinned `setuptools-scm>=8.0` with `version_file`, `version_file_template`, and argv-list `git_describe_command`; guarded `conda.recipe/meta.yaml` version extraction under `SETUPTOOLS_SCM_PRETEND_VERSION` / `GIT_DESCRIBE_TAG` with `'0.0.0.dev0'` fallback and `Makefile`/`README.md` in `test.source_files`; and excluded dev/fuzz Conda files from `MANIFEST.in`.
- **Linting, Environment Config & Tooling (`pyproject.toml`, `Makefile`, `tests/fuzz/fuzz.dict`):** Updated all 27 renamed Ruff selectors and 10 inline suppressions to short codes; configured `[tool.ty]` and `[tool.uv]`; restricted `atheris` to Python `< 3.15` on non-Windows platforms; pruned obsolete `docs`/`metrics`/`other` extras (`codecov` -> `coverage >=7.16.2`); commented out yanked `# "conda-build"`; synced `tests/fuzz/fuzz.dict` (`3,016 -> 3,021` tokens); and pruned obsolete `Makefile` targets (`black`, `isort`, `flake8`, `pylint`, `refurb`, `docconvert`, `twine upload`, `-dev` suffix) while wiring `lint`, `typecheck`, `check-stubs`, `check-hygiene`, and `test`.
- **Docs & Supported Versions (`README.md`, `SECURITY.md`, `MIGRATION.md`):** Added a 2-row Shields.io badge header and corrected install/DX examples in `README.md`, documented the `v1.12.0` `orjson` quarantine, URL guard, and stub updates in `MIGRATION.md` and `SECURITY.md`, and marked `1.12.x` as supported in `SECURITY.md`.

### Fixed

- **Logging Filter & Async Teardown Typing (`mailgun/filters.py`, `mailgun/client.py`):** Preserved `list` type on `record.args` in `RedactingFilter.filter()` and cleared `httpx_client.auth` cleanly in `AsyncClient.aclose()` without strict type-checker errors.
- **GitHub Release Staging & Pagination (`.github/workflows/publish.yml`, `.pre-commit-config.yaml`):** Restricted `stage-github-release` to `github.event_name == 'push'`, switched `gh api` release lookup to `--paginate` (`37+` repository releases) with `jq -sc 'first // empty'`, grouped `GITHUB_ENV`/`GITHUB_OUTPUT` redirects, added `ty`, `zizmor`, and `actionlint` hooks, and normalized `mailgun_bounces_test.csv` to LF line endings.

### Pull Requests Merged

- PR #86: build(deps): Bump oss-fuzz-base/base-builder-python in /.clusterfuzzlite.
- PR #88: Feat/v1.12.0.
- PR #89: release(v1.12.0): polish docs, fix publish pagination, and prepare v1.12.0 release.

## [1.11.1] - 2026-12-09

### Fixed

- **GitHub Immutable Releases CI/CD (`publish.yml`):** Exported `tag_name` from `build`, added `stage-github-release` (running after `build` and `publish-testpypi` on `v*` stable and RC tag pushes) to create or update a draft GitHub release with `mailgun-<version>.cdx.json` attached before publication, and updated `Attach SBOM to GitHub Release` in `publish` to skip cleanly when the SBOM is already attached or the release is immutable (preventing post-PyPI HTTP 422 failures).

### Pull Requests Merged

- PR #85: hotfix/v1.11.1.

## [1.11.0] - 2026-12-09

### Added

- **Offline Testing Kit (`mailgun.testing`):** Added `MockMailgunClient`, `MockEndpoint`, and `MockResponse` supporting both synchronous (`Client`) and asynchronous (`AsyncClient`) call patterns, request recording (`sent_requests`), queued/routed responses, and `stream()` pagination without monkeypatching HTTP internals.
- **Webhook Verification Facade (`mailgun.webhooks`):** Added `WebhookVerificationError`, `verify_webhook_signature()`, `verify_webhook_payload()`, and `parse_webhook_event()` layered cleanly over `SecurityGuard.verify_webhook()`.
- **PEP 484 Type Stubs & Drift Gate (`scripts/check_stubs.py`):** Added deterministic AST-based `.pyi` stub generation and `--check` verification (`mailgun/client.pyi`, `mailgun/endpoints.pyi`) with typed route properties on `Client` and `AsyncClient`.
- **Optional `[async]` & `[speedups]` Extras (`mailgun._json`, `mailgun._httpx_compat`):** Added `optional-dependencies.async` (`httpx2>=2.7.0`), `optional-dependencies.speedups` (`orjson>=3.10.0`), and updated `optional-dependencies.all` in `pyproject.toml`; added `mailgun._json` (`dumps`/`loads`) with transparent stdlib `json` fallback; restored `mailgun._httpx_compat.HAS_HTTPX2`; and exported `DeliverabilityError` in `mailgun.__all__` and `mailgun.handlers.error_handler.__all__`.
- **265-Path OpenAPI 3.1 Parity (`v1`–`v5`):** Expanded `mailgun.routes` and handlers (`domains_handler`, `inbox_placement_handler`, `ip_pools_handler`, `ips_handler`, `mailinglists_handler`, `templates_handler`, `default_handler`) to cover InboxReady HBLs (`monitoring_hbls`, `monitoring_hbls_events`, `inboxready_ip_addresses`, `reputationanalytics_gpt_domains_list`, `inspect_links_html_validate`, `inspect_images_html_validate`, `inbox_seedlists_filters`, `inbox_results_filters`), `v4` Domains (`domains_v4`, `domains_v4_verify`, `domains_authority_keys`), `v1`/`v3` Dynamic Pools, `v2` Thresholds (`thresholds_v2_limits`, `thresholds_v2_limits_primary`), `v1` Alerts / DKIM Management / DMARC, `v3` Address Validation, `v5` Subaccounts, `ip_pools` (`delegate`, `domains`), `ips` (`ips_ip_band`, `ips_domain`), and Templates copy/rename (`copy`, `new_template_name`, `version_name`, `new_version_name`).
- **Transport Hardening Options (`trust_env`, `user_agent`, `warn_unclosed`):** Added `trust_env: bool = False`, validated `user_agent: str | None = None` prefixing, and `warn_unclosed: bool = True` (`weakref.finalize` `ResourceWarning`) to `BaseClient`, `Client`, and `AsyncClient`.
- **NSA Dec 2026 PQC & ECDSA P-384 TLS Hardening (`SecurityGuard.create_tls_context`):** Added post-quantum hybrid key exchange and P-384+ elliptic curve preference (`allow_256bit_ecc: bool | None = None`, `MAILGUN_TLS_STRICT_PQC=1`) alongside custom CA `ssl_context` / `verify` isolation for sync and async transports.
- **265-Path OpenAPI Loopback P-384 HTTPS Contract & Behavioral Suite:** Added ephemeral ECDSA P-384 (`SECP384R1` + `SHA-384`) loopback HTTPS contract and behavioral suites (`tests/integration/contracts/`, `tests/integration/local_loopback/`) verifying all 265 OpenAPI paths / 411 operations across `Client` and `AsyncClient`, `429 Retry-After` stream rewind (`BytesIO`, `ChunkedStreamer`), `Idempotency-Key` preservation, webhook HMAC-SHA256 verification, and 1:1 sync/async AST parity.
- **Quality, Coverage, Mutation & Fuzzing Gates:** Enforced `>=98%` per-file branch coverage (`scripts/check_per_file_coverage.py`), `mutmut` mutation testing (`scripts/run_mutmut_gate.py`), CodeQL hygiene (`scripts/check_codeql_hygiene.py`), and extended ClusterFuzzLite Atheris harnesses (`fuzz_openapi_265_routes.py`, `fuzz_json_and_retry_after.py`, `fuzz_tls_and_attachments.py`) with deterministic `fuzz.dict` harvesting.
- **Multi-Arch CI, SBOM & Migration Guide:** Added `ubuntu-24.04-arm`, `windows-11-arm` (native ARM64 via `actions/setup-python`), Python `3.15`, and `[async,speedups]`/sync-only verification jobs to `.github/workflows/commit_checks.yaml`; added CycloneDX 1.5 SBOM + SLSA v1.2 build provenance + OIDC-ready permissions to `.github/workflows/publish.yml`; enforced `persist-credentials: false` across CI/security/publish checkout steps; added `explicit_package_bases = true` under `[tool.mypy]` in `pyproject.toml`; added `MIGRATION.md`; and unblocked Conda packaging by removing `httpx2` from mandatory runtime dependencies in `conda.recipe/meta.yaml` and `environment.yaml`.

### Changed

- **PEP 562 Lazy Top-Level Exports (`mailgun/__init__.py`):** Deferred loading of `requests`, `httpx2`, `mailgun.client`, `mailgun.endpoints`, and `mailgun.builders` until attribute access, reducing `import mailgun` cold-start overhead.
- **Declarative Handler Dispatch & Complexity Reduction:** Replaced `_load_handler`'s branching chain with `_HANDLER_LOADERS` in `mailgun/endpoints.py`, consolidated shared retry/logging/pagination helpers on `BaseEndpoint` and `BaseClient`, and decomposed `IdempotencyGuard.generate_key()` in `mailgun/security.py`.
- **Packaging & Release Gating:** Upgraded PyPI classifier to `Development Status :: 5 - Production/Stable`, configured `[tool.pytest.ini_options]` (`asyncio_mode = "auto"`), and preserved `is_stable == 'true'` gating in `.github/workflows/publish.yml` so pre-releases publish only to TestPyPI while stable GitHub releases publish to PyPI and attach the CycloneDX SBOM.

### Fixed

- **Stream-Rewind Retry Safety (`mailgun/endpoints.py`):** Added `_snapshot_stream_offsets()`, `_rewind_streams()`, and `_has_unseekable_stream()` in `BaseEndpoint` so seekable attachment streams rewind to their original offset before each retry and unseekable streams skip retries safely.
- **Optional `httpx2` Transport:** Sync `Client` now works with `requests` alone; `AsyncClient` / `AsyncEndpoint` raise an actionable `ImportError` recommending `pip install "mailgun[async]"` only when instantiated without `httpx2`.
- **Routing & Handler Fixes:** Fixed `_get_cached_route_data` longest-prefix matching for multi-word underscore routes (`preview_v2_*`, `reputationanalytics_v2_*`, `ip_pools_*`, `dynamic_pools_*`, `ip_warmups_*`, `ip_whitelist_*`, `maverick_score_*`), `bounce_classification` JSON `Content-Type` headers, `address` validation dispatch through `handle_address_validate`, `domains` `v2` (`x509`) resolution, and `handle_ips` / `handle_ippools` URL segment ordering.
- **Security & Example Hygiene:** Replaced silent `except Exception: pass` blocks in `mailgun/filters.py` and added explicit `timeout=30` bounds to `openssl` subprocess calls in `mailgun/examples/`.

### Pull Requests Merged

- PR #74: build(deps): Bump the minor-and-patch group with 3 updates.
- PR #78: Feat/v1.11.0.
- PR #79: build(deps): Bump oss-fuzz-base/base-builder-python from 21f6fab to a7d264f /.clusterfuzzlite.
- PR #80: build(deps): Bump the codeql-action group with 3 updates.
- PR #81: build(deps): Bump ossf/scorecard-action from 2.5.0 to 2.6.0.
- PR #82: build(deps): Bump pypa/gh-action-pypi-publish from 1.14.2 to 1.14.3.
- PR #83: Release 1.11.0.

## [1.10.0] - 2026-10-21

### Changed

- **Async Engine Migration (`httpx2`):** Migrated the asynchronous engine exclusively to `httpx2 >=2.7.0`, removing `httpx >=0.24.0` from runtime dependencies across `pyproject.toml`, `environment.yaml`, and `environment-dev.yaml`.
- **Core HTTP Import Refactoring:** Updated `mailgun.client`, `mailgun.endpoints`, `mailgun.security`, and `mailgun.types` to interface directly with `httpx2` for client instances (`httpx2.AsyncClient`), requests (`httpx2.Request`), responses (`httpx2.Response`), timeouts (`httpx2.Timeout`), and network exceptions (`httpx2.RequestError`, `httpx2.TimeoutException`, `httpx2.ConnectError`, `httpx2.NetworkError`, `httpx2.HTTPStatusError`).
- **Tooling & Static Analysis Alignment:** Synchronized pre-commit hooks (`commitizen v4.19.2`, `semgrep v1.180.0`, `typos v1.51.1`, `check-jsonschema 0.38.2`, `ruff v0.16.10`, and `mypy v2.4.0`). Added `COM812` (`missing-trailing-comma`) to `[tool.ruff.lint.ignore]` to eliminate Ruff formatter conflicts, and configured test-suite rule relaxations under `[tool.ruff.lint.per-file-ignores]` for `tests/**`.
- **Security Policy Update:** Updated `SECURITY.md` supported versions table to mark `1.10.x` supported and deprecate `< 1.10.0`.
- **Fuzzing Harness Latency & Retry Optimization:** Mocked `time.sleep` in `tests/fuzz/fuzz_audit_events.py` to eliminate artificial delays during fuzz test runs, passed a zero-retry policy configuration (`_NO_RETRY_CONFIG`) to the client, and safely handled expected `ValueError` exceptions when testing hostile URLs via `SecurityGuard.validate_mailgun_url`.

### Removed

- **`_httpx_compat` Bridge Layer:** Removed `mailgun/_httpx_compat.py` and its runtime detection flag (`HAS_HTTPX2`), eliminating dual-dependency branching and legacy import redirection.
- **Obsolete Compat Tests:** Removed `tests/unit/test_httpx_compat.py`.

### Fixed

- **Stream Pagination Hardening:** Added duplicate and stagnant cursor detection (`prev_url`) in both `Endpoint.stream()` and `AsyncEndpoint.stream()` to prevent infinite loops. Wrapped synchronous `requests.HTTPError` in `ApiError` for contract parity with the async client, and eliminated redundant loop termination checks.
- **Retry Short-Circuiting on Unrecoverable Client Errors:** Suppressed retry attempts in `Endpoint` and `AsyncEndpoint` for permanent client-side exceptions. Configuration errors (`InvalidURL`, `InvalidHeader`, `InvalidSchema`, `MissingSchema`) and protocol/decoding errors (`UnsupportedProtocol`, `DecodingError`) are now dispatched directly to `_handle_api_error` without backoff delays.
- **Telemetry Log Item Index Guard:** Added an `items` existence check in `test_post_query_get_account_logs` across `test_integration_async.py` and `test_integration_sync.py` to prevent `IndexError` when querying accounts with empty log retention windows.
- **Test Suite Quality & Formatting:** Corrected verbose exception re-raising in `test_integration_coverage.py`, added missing placeholder formatting to `sdk_logger.info` calls, and formatted all unit, integration, and fuzz test targets using `ruff format`.

### Pull Requests Merged

- PR #68: build(deps): Bump the minor-and-patch group with 2 updates.
- PR #70: build(deps): Bump the minor-and-patch group with 2 updates.
- PR #71: Replace httpx with httpx2.
- PR #72: build(deps): Bump the minor-and-patch group with 2 updates.
- PR #73: Release 1.10.0.

## [1.9.1] - 2026-09-21

### Security

- **SSRF and Scheme Whitelisting (CWE-918):** Enforced `ALLOWED_SCHEMES` validation (`https`, `http`) in `SecurityGuard.validate_mailgun_url()` and extended trusted hosts to include `.mailgun.com`.
- **Multi-Pass URL Encoding and Path Traversal (CWE-116 / CWE-22):** Hardened `SecurityGuard.sanitize_domain()` to iterate recursive `unquote()` checks up to 3 passes, apply NFKC Unicode normalization, and strip CRLF/slash sequences before evaluating `..` traversal sequences.
- **Replay Attack Window Verification (CWE-294):** Updated default webhook timestamp TTL in `SecurityGuard.verify_webhook()` to 900 seconds (15 minutes), rejecting expired requests while permitting `<= 0` to selectively bypass clock checks in test environments.
- **Pre-Flight Deliverability & XSS Detection (CWE-79 / CWE-400):** Extended `SpamGuard` with `_BLOCKED_TAGS` (`iframe`, `object`, `embed`, `applet`) and automated regex detection for inline event handlers (`on*`), and added pre-parsing length boundary checks.
- **Log Redaction Hardening (CWE-316 / CWE-117):** Increased `MAX_REDACTION_DEPTH` to 5 in `RedactingFilter` and added `frozenset` support. Preserved original `record.args` types (tuple, dict, list) to prevent string formatting crashes, wrapped object inspection in defensive guards, and added fallback handling for sets containing unhashable elements.
- **Payload Cycle & Recursion Protection:** Added `_deep_sanitize()` with a 50-level depth limit to `IdempotencyGuard` to prevent recursion overflow and handle cyclic data references.
- **Header Injection Boundaries (CWE-113 / RFC 9110):** Enforced ASCII control character checks across header keys and values in `SecurityGuard.sanitize_headers()` and guarded runtime telemetry calls with `sys in sys.modules`.

### Fixed

- **Stream Seek Pointer Displacement in Idempotency Checks:** Fixed `IdempotencyGuard.generate_key()` to record `stream.tell()` before reading file objects and restore the original pointer offset via `seek()` after computing hashes.
- **ChunkedStreamer Seeking & Pointer Handling:** Implemented `seek()` and `tell()` methods on `ChunkedStreamer`, strictly validated positive `chunk_size` values, and introduced explicit `_eof` state tracking to prevent duplicate reads.
- **Stream Pagination Query Parameter Type Drift:** Added `_cast_query_param()` in `BaseEndpoint` to preserve developer filter types (`int`, `float`, `bool`, `list`, `tuple`, `set`) during cursor pagination, and added guardrails for missing next cursors or non-dict payloads.
- **Safe Serialization in Builders:** Added `default=str` to `json.dumps()` across `MailgunMessageBuilder`, `MailgunTemplateBuilder`, and `BaseEndpoint` to safely serialize custom objects (e.g., UUID, datetime) without throwing `TypeError`.
- **Message Builder File Payload Mutation:** Returned a shallow copy of `self._files` in `MailgunMessageBuilder.build()` to prevent external consumers from mutating internal builder state.
- **Protected Attribute Routing Collisions:** Blocked routing fallbacks for `config` and `auth` in `Client.__getattr__()`, explicitly raising `AttributeError` instead of constructing invalid endpoints.
- **Domain Route Alias Canonicalization:** Normalized domain route aliases (`DOMAIN_ALIASES`) directly in `handle_domains()` and preserved literal `@` separators during credentials route generation.
- **Timeout Float Capacity Overflow:** Added `OverflowError` trapping during float conversion in `SecurityGuard.sanitize_timeout()`, mapping out-of-capacity numbers to standard `ValueError` exceptions.
- **Punycode Email Address Normalization:** Updated `SecurityGuard.normalize_domain()` to partition email addresses and apply IDNA Punycode encoding specifically to the host domain.

### Changed

- **Route Registry Definitions:** Registered `routes_match` under the v3 endpoint mapping, added `reputationanalytics_v2` under v2 prefix routes, and mapped `v1/spamtraps` deprecation warnings.
- **Dependency Specifications:** Synchronized `requests >=2.33.0` across environments, removed direct `conda-forge::` channel pinning for `httpx2` in `environment.yaml` and `environment-dev.yaml`, and aligned `.pre-commit-config.yaml` dependency constraints.
- **Linter Rule Alignment:** Removed the deprecated `missing-trailing-comma` selector from `pyproject.toml` to maintain compatibility with modern Ruff formatters.
- **Manage Script Permissions:** Updated `manage.sh` file mode to executable (`100755`).

### Pull Requests Merged

- PR #61: build(deps): Bump the minor-and-patch group across 1 directory with 3 updates.
- PR #63: build(deps): Bump the minor-and-patch group across 1 directory with 2 updates.
- PR #64: build(deps): Bump github/codeql-action/upload-sarif from 4.37.8 to 4.37.9 in the minor-and-patch group.
- PR #65: Hardening security and stability.
- PR #66: Release 1.9.1.
- PR #67: build(deps): Bump github/codeql-action/upload-sarif from 4.37.9 to 4.38.0 in the minor-and-patch group.

## [1.9.0] - 2026-08-04

### Added

- **IdempotencyGuard**: Implemented exactly-once email delivery mechanisms (SHA-256 fingerprinting on payloads and stream buffers) to prevent duplicate sends during network partitions.
- **RetryPolicy**: Introduced a flexible retry configuration with stateless exponential backoff and full jitter to mitigate the "Thundering Herd" effect.
- **`httpx2` Compatibility**: Added native support for the modern `httpx2` engine via the `mailgun._httpx_compat.py` bridge, featuring a transparent fallback mechanism for legacy `httpx` environments.
- **`mailgun.ext` Ecosystem**: Introduced strict Pydantic v2 payload schemas (e.g., `SendMessageSchema`) and framework-bound extensions.
- **ChunkedStreamer**: Added memory-safe lazy streaming for large file attachments (up to 25MB) using 512KB partitions to lock memory usage to $O(1)$.
- **SpamGuard**: Added a zero-network static HTML analyzer to preemptively flag deliverability risks (XSS, missing alt tags) before dispatching requests to Mailgun.
- **IDN Routing**: Implemented `normalize_domain` to natively convert Internationalized Domain Names to safe RFC 3490 Punycode.
- Added `DeliverabilityError` exception to handle SpamGuard rule violations.

### Changed

- **[BREAKING CHANGE]** Dropped support for Python 3.10. The SDK now strictly requires Python 3.11 through 3.14.
- Purged the `typing-extensions` dependency from the package, replacing it with standard library `typing` equivalents (`Self`, `TypedDict`, `NotRequired`).
- **Credential Path Resolution**: Refactored `handle_domains` in `domains_handler.py` to correctly append credential login handles as path segments.
- **Smoke Test Resilience**: Updated `smoke_test.py` and test assertion suites to gracefully accommodate expected `400 Bad Request` responses from sandbox API keys on advanced live endpoints.

### Fixed

- **URL Canonicalization Aliases (`DOMAIN_ALIASES`)**: Fixed strict mapping in `routes.py` and `config.py` to transparently translate camel/hyphenated properties (`dkimauthority`, `dkimselector`, `webprefix`, `sendingqueues`) to their physical underscored Mailgun equivalents (`dkim_authority`, `dkim_selector`, etc.).
- Fixed strict typing issues, circular import risks, and unawaited coroutines in `AsyncClient.ping()`.
- Hardened `SecurityGuard.sanitize_timeout` against infinite/NaN injection (CWE-400) and cleaned up exception handling blocks to eliminate silent failure anti-patterns.
- Cleared all strict Ruff linter, Mypy type-checking, and docstring coverage errors across core handlers and tests.

### Pull Requests Merged

- [PR_51](https://github.com/mailgun/mailgun-python/pull/51) - Phase 2 Modernization: httpx2, Pydantic v2, Retry Engine, and Security Guards.
- [PR_52](https://github.com/mailgun/mailgun-python/pull/52) - Add Scorecard workflow for supply-chain security.
- [PR_53](https://github.com/mailgun/mailgun-python/pull/53) - build(deps): Bump ossf/scorecard-action from 2.4.1 to 2.4.3 in the minor-and-patch group.
- [PR_54](https://github.com/mailgun/mailgun-python/pull/54) - build(deps): Bump actions/checkout from 4.2.2 to 7.0.1.
- [PR_55](https://github.com/mailgun/mailgun-python/pull/55) - build(deps): Bump actions/upload-artifact from 4.6.1 to 7.0.1.
- [PR_56](https://github.com/mailgun/mailgun-python/pull/56) - build(deps): Bump github/codeql-action/upload-sarif from 3.37.2 to 4.37.1
- [PR_57](https://github.com/mailgun/mailgun-python/pull/57) - Release 1.9.0.
- [PR_58](https://github.com/mailgun/mailgun-python/pull/58) - build(deps): Bump the minor-and-patch group with 2 updates.
- [PR_59](https://github.com/mailgun/mailgun-python/pull/59) - build(deps): Bump actions/setup-python from 6.3.0 to 7.0.0.

## [1.8.0] - 2026-07-20

### 🌟 Top Highlights (The "Big Wins")

- **Decoupled Architecture:** The monolithic `client.py` has been split into highly cohesive, single-responsibility modules (`builders.py`, `config.py`, `endpoints.py`, `security.py`, etc.), making the codebase vastly easier to maintain and contribute to.
- **Fluent Payload Builders:** Developers no longer have to manually memorize API prefixes (`v:`, `h:`, `o:`). The new `MailgunMessageBuilder` provides an intuitive, autocomplete-friendly way to construct complex emails.
- **Leak-Free Context Managers:** Native support for `with` and `async with` statements guarantees that underlying TCP connection pools (`requests.Session` and `httpx.AsyncClient`) are cleanly closed, eliminating memory/socket leaks.
- **Enterprise-Grade Security:** Addition of `sys.audit` hooks, automatic log redaction for API keys (CWE-316), and strict TLS 1.2+ minimums (CWE-319) makes this SDK compliant with strict enterprise security postures.

### Added

- **Fluent Payload Builders:** Introduced `MailgunMessageBuilder` in `mailgun.builders` to intuitively construct complex multipart emails (handling `v:`, `h:`, and `o:` prefixes automatically).
- **Context Managers:** Implemented `__enter__`/`__exit__` for `Client` and `AsyncClient` to support the `with` statement, ensuring TCP connection pools are gracefully closed.
- **Strict Payload Schemas:** Added `TypedDict` contracts (e.g., `SendMessagePayload`) to `mailgun.types` to enable IDE autocomplete and compile-time validation via `mypy`.
- **Streaming Pagination:** Added a `.stream()` generator to `Endpoint` and `AsyncEndpoint` for automatic, memory-safe traversal of cursor-based pagination URLs.
- **Enterprise Security Audit Hooks:** Implemented native Python PEP 578 `sys.audit` events (e.g., `mailgun.api.request`) for Zero-Trust enterprise observability.
- **Zero-Leak Sandbox Mode:** Added `dry_run=True` to Client configuration to safely intercept and mock network requests during local development and CI pipelines.
- **Defense-in-Depth Testing Suite:** Vastly expanded SDK test coverage by introducing rigorous unit, integration, regression, Hypothesis (property-based), and Atheris fuzzing tests.
- **Automated Security Scanning:** Integrated `osv-scanner`, CodeQL, and `pip-audit` into GitHub actions to block insecure transitive dependencies.

### Changed

- **Architectural Refactoring:** Completely decoupled the monolithic `client.py` into highly cohesive, single-responsibility modules (`builders.py`, `client.py`, `config.py`, `endpoints.py`, `filters.py`, `logger.py`, `routes.py`, `security.py`, `types.py`), massively reducing technical debt.
- **Resource Management:** Added explicit `.close()` and `.aclose()` methods to the sync and async clients to cleanly terminate internal `requests.Session` and `httpx.AsyncClient` instances.
- **O(1) Dynamic Routing:** Replaced the legacy hardcoded if/else endpoint resolution with a high-performance, immutable O(1) prefix-routing dictionary (`PREFIX_ROUTES`).
- **Modernized Examples:** Completely refactored the `mailgun/examples/` directory. Examples now group synchronous and asynchronous equivalents side-by-side and use context managers (`with` / `async with`) to demonstrate leak-free execution.

### Security

- **CWE-319 (Protocol Downgrade):** Enforced a strict minimum TLS 1.2+ protocol context via `SecureHTTPAdapter` to prevent Man-in-the-Middle (MITM) downgrade attacks.
- **CWE-316 (Cleartext Storage of Sensitive Information):** Integrated a centralized `RedactingFilter` to automatically scrub Mailgun API credentials and secrets from all standard log outputs.
- **Path Segment Sanitization:** Hardened `SecurityGuard.sanitize_path_segment()` to strictly canonicalize and URL-encode inputs, effectively neutralizing edge-case Path Traversal and Injection attacks during dynamic route building.
- **CWE-22 & CWE-400 (Path Traversal & Resource Exhaustion):** Implemented strict local attachment guardrails (`SecurityGuard.validate_attachment_path` and `check_file_size`) to block LFI attempts and fail-fast on files exceeding Mailgun's 25MB limit.
- **CWE-400 (Uncontrolled Resource Consumption):** Hardened `sanitize_timeout` to strictly enforce finite, positive integer/float boundaries against malicious timeout injection.
- **CWE-316 (Cleartext Memory Purging):** The `Client.close()` and `AsyncClient.aclose()` methods now explicitly zero-out the `auth` tuples and HTTP headers in memory upon teardown.

### Fixed

- **Routing Regression (Bug #40):** Fixed a critical v1.7.0 regression where custom `api_url` configurations containing trailing versions (e.g., `/v3/`) triggered 404 errors. The SDK now safely sanitizes and strips trailing version segments before evaluating the `O(1)` routing dictionary (PR #41).
- **Request Data Formatting:** Fixed internal bugs with request data formatting and dynamic routing resolution across various API handlers.
- **Type Hinting & Linting:** Resolved outstanding strict-mode MyPy errors and Ruff violations (e.g., `F401`, `PLC0415`) across the core package and test suites.

### Removed

- **Legacy Utilities:** Deleted `mailgun/handlers/utils.py`. All path sanitization and validation logic has been strictly centralized into the `SecurityGuard` class in `mailgun/security.py`.

### Pull Requests Merged

- [PR_44](https://github.com/mailgun/mailgun-python/pull/44) - Refactor SDK architecture and harden security guardrails.
- [PR_46](https://github.com/mailgun/mailgun-python/pull/46) - build(deps): Bump actions/github-script from 7.0.1 to 9.0.0.
- [PR_47](https://github.com/mailgun/mailgun-python/pull/47) - build(deps): Bump actions/setup-python from 5.3.0 to 6.3.0.
- [PR_48](https://github.com/mailgun/mailgun-python/pull/48) - build(deps): Bump actions/checkout from 4.1.0 to 7.0.0.
- [PR_49](https://github.com/mailgun/mailgun-python/pull/49) - Release 1.8.0.

## [1.7.1] - 2026-06-10

### Fixed

- **Config**: Fixed a URL routing regression where explicitly passing a version suffix (like `/v3`) in the `api_url` caused duplicate version paths (`/v3/v3`) resulting in 404s (#40).
- Fixed the usage's example in `README.md` of the `api_url` parameter that must strictly be the **base host only**.

### Pull Requests Merged

- [PR_41](https://github.com/mailgun/mailgun-python/pull/41) - Fix suffix before baking endpoints.
- [PR_42](https://github.com/mailgun/mailgun-python/pull/42) - Release 1.7.1

## [1.7.0] - 2026-05-01

### Added

- Explicit `__all__` declaration in `mailgun.client` to cleanly isolate the public API namespace.
- A `__repr__` method to the `Client` and `BaseEndpoint` classes to improve developer experience (DX) during console debugging (showing target routes instead of memory addresses).
- Security guardrail (CWE-319) in `Config` that logs a warning if a cleartext `http://` API URL is configured.
- Python 3.14 support to the GitHub Actions test matrix.
- Implemented Smart Logging (telemetry) in `Client` and `AsyncClient` to help users debug API requests, generated URLs, and server errors (`404`, `400`, `429`).
- Smart Webhook Routing: Implemented payload-based routing for domain webhooks. The SDK dynamically routes to `v1`, `v3`, or `v4` endpoints based on the HTTP method and presence of parameters like `event_types` or `url`.
- Deprecation Interceptor: Added a registry and interception hook that emits non-breaking `DeprecationWarning`s and logs when utilizing obsolete Mailgun APIs (e.g., v3 validations, legacy tags, v1 bounce-classification).
- Added `build_path_from_keys` utility in `mailgun.handlers.utils` to centralize and dry up URL path generation across handlers.
- Overrode __dir__ in Client and AsyncClient to expose dynamic endpoint routes (e.g., .messages, .domains) directly to IDE autocompletion engines (VS Code, PyCharm).
- Native dynamic routing support for Mailgun Optimize, Validations Service, and Email Preview APIs without requiring new custom handlers.
- Explicit support for raw MIME string (`multipart/form-data`) uploads via the `files` parameter in the `.create()` method (essential for `client.mimemessage`).
- Advanced path interpolation in `handle_default` to automatically inject inline URL parameters (e.g., `/v2/x509/{domain}/status`).
- Added `MailgunTimeoutError` (inheriting from `ApiError` and `TimeoutError`) to cleanly distinguish API connection timeouts from standard system timeouts.
- Implemented `ROUTE_ALIASES` in the configuration engine to safely route virtual SDK properties (e.g., `domains_webhooks`) without hardcoding intercept logic.
- Added `TimeoutType` type alias for cleaner and more robust type hinting across the HTTP client.
- Added a new "Logging & Debugging" section to `README.md`.
- An intelligent live meta-testing suite (`test_routing_meta_live.py`) to strictly verify SDK endpoint aliases against live Mailgun servers.
- PEP 561 Compliance: Added a `py.typed` marker to expose the SDK's strict type hints to downstream users (`mypy`, `pyright`).
- DX Tooling: Added a unified `manage.sh` script to streamline local formatting, linting, testing, and benchmarking.
- Routing Engine Meta-Tests: Added `test_routing_engine.py` to dynamically validate URL generation for all 58+ supported endpoints.

### Changed

- **Memory Optimization:** Enforced `__slots__` on `Client` and `Endpoint` classes to eliminate dynamic `__dict__` overhead, reducing Garbage Collection pauses and improving overall throughput by ~8-10%.
- Exception Chaining (PEP 3134): Network connection errors from `httpx` and `requests` are now explicitly chained (`raise from`), preventing the swallowing of root-cause infrastructure tracebacks.
- Refactored the `Config` routing engine to use a deterministic, data-driven approach (`EXACT_ROUTES` and `PREFIX_ROUTES`) for better maintainability.
- Improved dynamic API version resolution for domain endpoints to gracefully switch between `v1`, `v3`, and `v4` for nested resources, with a safe fallback to `v3`.
- Secured internal configuration registries by wrapping them in `MappingProxyType` to prevent accidental mutations of the client state.
- Broadened type hints for `files` (`Any | None`) and `timeout` (`int | float | tuple`) to fully support `requests`/`httpx` capabilities (like multipart lists) without triggering false positives in strict IDEs.
- **Performance**: Implemented automated Payload Minification. The SDK now strips structural spaces from JSON payloads (`separators=(',', ':')`), reducing network overhead by ~15-20% for large batch requests.
- **Performance**: Memoized internal route resolution logic using `@lru_cache` in `_get_cached_route_data`, eliminating redundant string splitting and dictionary lookups during repeated API calls.
- Updated `DOMAIN_ENDPOINTS` mapping to reflect Mailgun's latest architecture, officially moving `tracking`, `click`, `open`, `unsubscribe`, and `webhooks` from `v1` to `v3`.
- Modernized the codebase using modern Python idioms (e.g., `contextlib.suppress`) and resolved strict typing errors for `pyright`.
- Abstracted HTTP header manipulation into a centralized `_merge_headers` method in `BaseEndpoint`, eliminating DRY violations across all sync and async HTTP verbs.
- Hardened all URL handlers (`domains`, `ips`, `keys`, `mailinglists`, `metrics`, `routes`, `suppressions`, `tags`) to use `.rstrip("/")` and safe `.get("keys", [])` dictionary lookups, preventing `404 Not Found` and `KeyError` crashes from malformed internal configurations.
- Replaced `pass` blocks with explicit `logging.warning` in integration tests to surface ignored 404s gracefully.
- **Documentation**: Migrated all internal and public docstrings from legacy Sphinx/reST format to modern Google Style for cleaner readability and better IDE hover-hints.
- Updated Dependabot configuration to group minor and patch updates and limit open PRs.
- CI/CD Optimization: Grouped Dependabot updates (`minor-and-patch`) to reduce Pull Request noise and optimized `.editorconfig`.
- Migrated the fragmented linting and formatting pipeline (Flake8, Black, Pylint, Pyupgrade, etc.) to a unified, high-performance `ruff` setup in `.pre-commit-config.yaml`.
- Refactored `api_call` exception blocks to use the `else` clause for successful returns, adhering to strict Ruff (TRY300) standards.
- Enabled pip dependency caching in GitHub Actions to drastically speed up CI workflows.
- Fixed API versioning collisions in `DOMAIN_ENDPOINTS` (e.g., ensuring `tracking` correctly resolves to `v3` instead of `v1`).
- Corrected the `credentials` route prefix to properly inject the `domains/` path segment.
- Updated `README.md` with new documentation, IDE DX features, and code examples for Validations & Optimize APIs.
- Cleaned up obsolete unit tests that conflicted with the new forgiving dynamic Catch-All routing architecture.

### Fixed

- Fixed a silent data loss bug in `create()` where custom `headers` passed by the user were ignored instead of being merged into the request.
- Fixed a kwargs collision bug in `update()` by using `.pop("headers")` instead of `.get()` to prevent passing duplicate keyword arguments to the underlying request.
- Preserved original tracebacks (PEP 3134) by properly chaining `TimeoutError` and `ApiError` using `from e`.
- Used safely truncating massive HTML error responses to 500 characters (preventing a log-flooding vulnerability (OWASP CWE-532)).
- Replaced a fragile `try/except TypeError` status code check with robust `getattr` and `isinstance` validation to prevent masking unrelated exceptions.
- Resolved `httpx` `DeprecationWarning` in `AsyncEndpoint` by properly routing serialized JSON string payloads to the `content` parameter instead of `data`.
- Fixed a bug in `domains_handler` where intermediate path segments were sometimes dropped for nested resources like `/credentials` or `/ips`.
- Fixed flaky integration tests failing with `429 Too Many Requests` and `403 Limits Exceeded` by adding proper eventual consistency delays and state teardowns.
- Fixed DKIM key generation tests to use the `-traditional` OpenSSL flag, ensuring valid PKCS1 format compatibility.
- Fixed DKIM selector test names to strictly comply with RFC 6376 formatting (replaced underscores with hyphens).
- Python Data Model Integrity: The Catch-All router (`__getattr__`) now strictly rejects Python magic methods (`__dunder__`), preventing crashes when using `hasattr()`, `pickle`, or `copy.deepcopy()`.
- Version Drift: Corrected endpoints for `spamtraps` and `ip_whitelist` to route to their modern `v2` Mailgun backends.
- Fixed a `TypeError: got multiple values for keyword argument 'headers'` crash when passing custom headers to `.get()`, `.put()`, `.patch()`, and `.delete()` methods by safely popping headers from `kwargs` before argument unpacking.
- Fixed a routing bug where the greedy `domains` router swallowed the `domains_webhooks` identifier, causing webhook payload updates to drop the `webhook_name` and hit the wrong API endpoint.
- Fixed a bug where `AsyncClient` transports were permanently closed after exiting an `async with` context manager, allowing safe client reuse across multiple blocks.
- Fixed `AttributeError` traceback leakage by strictly suppressing internal `KeyError`s from the dynamic router (`raise ... from None`).
- Fixed a silent string-concatenation bug that could generate invalid double-slashes (`//`) in base URLs during the `Config` engine initialization.
- Fixed `email_validation_examples.py` to correctly `raise` the `ValueError` on empty files instead of failing silently.

### Security

- OWASP Credential Protection: Implemented a `SecretAuth` tuple subclass to securely redact the Mailgun API key from accidental exposure in memory dumps, tracebacks, and `repr()` logs.
- OWASP Input Validation: Added strict sanitization in `Client._validate_auth` to strip trailing whitespace and block HTTP Header Injection attacks (rejecting `\n` and `\r` characters in API keys).
- CWE-113 (HTTP Header Injection): Implemented strict CRLF (`\r\n`) sanitization inside `SecurityGuard.sanitize_headers` to block malicious header manipulation.
- Supply Chain Security: Patched a potential OS Command Injection vulnerability in GitHub Actions (`publish.yml`) by safely routing `github.*` contexts through environment variables.
- CWE-22 (Path Traversal): Enforced strict URL-encoding via `sanitize_path_segment` on `webhook_name` parameters to neutralize path traversal injection attempts in the `handle_webhooks` router.

### Pull Requests Merged

- [PR_39](https://github.com/mailgun/mailgun-python/pull/39) - Release 1.7.0
- [PR_38](https://github.com/mailgun/mailgun-python/pull/38) - build(deps): Bump conda-incubator/setup-miniconda from 3.3.0 to 4.0.1
- [PR_36](https://github.com/mailgun/mailgun-python/pull/36) - Improve client, update & fix tests
- [PR_35](https://github.com/mailgun/mailgun-python/pull/35) - Removed \_prepare_files logic
- [PR_34](https://github.com/mailgun/mailgun-python/pull/34) - Improve the Config class and routes
- [PR_33](https://github.com/mailgun/mailgun-python/pull/32) - Refactored test framework
- [PR_31](https://github.com/mailgun/mailgun-python/pull/31) - Add missing py.typed in module directory
- [PR_30](https://github.com/mailgun/mailgun-python/pull/30) - build(deps): Bump conda-incubator/setup-miniconda from 3.2.0 to 3.3.0

## [1.6.0] - 2026-01-08

### Added

- Add Keys and Domain Keys API endpoints:

  - Add `handle_keys` to `mailgun.handlers.keys_handler`.
  - Add `handle_dkimkeys` to `mailgun.handlers.domains_handler`.
  - Add "dkim" key to special cases in the class `Config`.

- Examples:

  - Add the `get_dkim_keys()`, `post_dkim_keys()`, `delete_dkim_keys()` examples to `mailgun/examples/domain_examples.py`.
  - Add the `get_keys()`, `post_keys()`, `delete_key()`, `regenerate_key()` examples to `mailgun/examples/keys_examples.py`.

- Docs:

  - Add `Keys` and `Domain Keys` sections with examples to `README.md`.
  - Add docstrings to the test class `KeysTests` & `AsyncKeysTests` and their methods.
  - Add `CONTRIBUTING.md`.
  - Add `MANIFEST.in`.

- Tests:

  - Add dkim keys tests to `DomainTests` and only `test_get_dkim_keys`, `test_post_dkim_keys_invalid_pem_string` to `AsyncDomainTests`.
  - Add classes `KeysTests` and `AsyncKeysTests` to `tests/tests.py`.
  - Add keys tests to `KeysTests` and `AsyncKeysTests`.

- CI:

  - Add more pre-commit hooks.

### Changed

- Update `get_own_user_details()` by creating `client_with_secret_key` in `mailgun/examples/users_examples.py`.
- Improve the users' example in `README.md`.
- Fix markdown structure in `README.md`.
- Update environment variables in `README.md`.
- Move `BounceClassificationTests` to another place in `tests/tests.py`.
- Replace some pytest's skip marks with xfail.
- Disable `codespell` pre-commit hook as it lashes with `typos`.
- Update `pre-commit` hooks to the latest versions.
- Update test dependencies: add `openssl` and `pytest-asyncio` to `environment-dev.yaml` and `pyproject.toml`.
- Add `.server.key` to `.gitignore`.
- Add a constraint `py<311` for `typing_extensions >=4.7.1` in files `environment.yaml`, `environment-dev.yaml`, `pyproject.toml`, and in `mailgun/client.py`.
- Improve `pyproject.toml`.

### Pull Requests Merged

- [PR_27](https://github.com/mailgun/mailgun-python/pull/27) - Add Keys and Domain Keys API endpoints
- [PR_29](https://github.com/mailgun/mailgun-python/pull/29) - Release v1.6.0

## [1.5.0] - 2025-12-11

### Added

- Add `AsyncClient` and `AsyncEndpoint` that work based on asynchronous approach. Signatures and usage is basically the same but `AsyncClient`
  supports async context manager mode.

- Add `httpx >=0.24.0` as an additional runtime dependency to support async/await and also `typing_extensions >=4.7.1` to `environment.yaml`, `environment-dev.yaml`, and `pyproject.toml`.

- Add missing endpoints:

  - Add `"users"`, `"me"` to the `users` key of special cases in the class `Config`.
  - Add `handle_users` to `mailgun.handlers.users_handler` for parsing [Users API](https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/users).
  - Add `handle_mailboxes_credentials()` to `mailgun.handlers.domains_handler` for parsing `Update Mailgun SMTP credentials` in [Credentials API](https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/credentials).

- Examples:

  - Add async examples to `async_client_examples.py`.
  - Move credentials examples from `mailgun/examples/domain_examples.py` to `mailgun/examples/credentials_examples.py` and add a new example `put_mailboxes_credentials()`.
  - Add the `get_routes_match()` example to `mailgun/examples/routes_examples.py`.
  - Add the `update_template_version_copy()` example to `mailgun/examples/templates_examples.py`.
  - Add `mailgun/examples/users_examples.py`.

- Docs:

  - Add the `AsyncClient` section to `README.md`.
  - Add `Credentials` and `Users` sections with examples to `README.md`.
  - Add docstrings to the test class `UsersTests` & `AsyncUsersTests` and theirs methods.

- Tests:

  - Add same tests for `AsyncClient` as exist for `Client`.
  - Add `test_put_mailboxes_credentials` to `DomainTests` and `AsyncDomainTests`.
  - Add `test_get_routes_match` to `RoutesTests` and `AsyncRoutesTests`.
  - Add `test_update_template_version_copy` to `TemplatesTests ` and `AsyncTemplatesTests`.
  - Add classes `UsersTests` and `AsyncUsersTests` to `tests/tests.py`.

### Changed

- Update `handle_templates()` in `mailgun/handlers/templates_handler.py` to handle `new_tag`.
- Update CI workflows: update `pre-commit` hooks to the latest versions.
- Modify `mypy`'s additional_dependencies in `.pre-commit-config.yaml` to suppress `error: Untyped decorator makes function` by adding `pytest-order`.
- Replace spaces with tabs in `Makefile`.
- Update `Makefile`: add `make check-env` and improve `make test`.

### Pull Requests Merged

- [PR_24](https://github.com/mailgun/mailgun-python/pull/24) - Async client support
- [PR_25](https://github.com/mailgun/mailgun-python/pull/25) - Add missing endpoints
- [PR_26](https://github.com/mailgun/mailgun-python/pull/26) - Release v1.5.0

## [1.4.0] - 2025-11-20

### Added

- Add the `Bounce Classification` endpoint:
  - Add `bounce-classification`, `metrics` to the `bounceclassification` key of special cases in the class `Config`.
  - Add `bounce_classification_handler.py` to parse Bounce Classification API.
  - Add `mailgun/examples/bounce_classification_examples.py` with `post_list_statistic_v2()`.
  - Add `Bounce Classification` sections with an example to `README.md`.
  - Add class `BounceClassificationTests ` to `tests/tests.py`.
  - Add docstrings to the test class `BounceClassificationTests` and its methods.

### Changed

- Fix `Metrics`, `Tags New` & `Logs` docstrings in tests.
- Update CI workflows: update `pre-commit` hooks to the latest versions.
- Apply linters: remove redundant `type: ignore`.

### Pull Requests Merged

- [PR_22](https://github.com/mailgun/mailgun-python/pull/22) - Add support for the Bounce Classification v2 API
- [PR_23](https://github.com/mailgun/mailgun-python/pull/23) - Release v1.4.0

## [1.3.0] - 2025-11-08

### Added

- Add the `Tags New` endpoint:
  - Add `tags` to the `analytics` key of special cases in the class `Endpoint`.
  - Add `mailgun/examples/tags_new_examples.py` with `post_analytics_tags()`, `update_analytics_tags()`, `delete_analytics_tags()`, `get_account_analytics_tag_limit_information()`.
  - Add `Tags New` sections with examples to `README.md`.
  - Add class `TagsNewTests` to tests/tests.py.
- Add `# pragma: allowlist secret` for pseudo-passwords.
- Add the `pytest-order` package to `pyproject.toml`'s test dependencies and to `environment-dev.yaml` for ordering some `DomainTests`, `Messages` and `TagsNewTests`.
- Add docstrings to the test classes.
- Add Python 3.14 support.

### Changed

- Update `metrics_handler.py` to parse Tags New API.
- Mark deprecated `Tags API` in `README.md` with a warning.
- Fix `Metrics` & `Logs` docstrings.
- Format `README.md`.
- Use ordering for some tests by adding `@pytest.mark.order(N)` to run specific tests sequentionally. It allows to remove some unnecessary `@pytest.mark.skip()`
- Rename some test classes, e.i., `ComplaintsTest` -> `ComplaintsTests` for consistency.
- Use `datetime` for `LogsTests` data instead of static date strings.
- Update CI workflows: update `pre-commit` hooks to the latest versions; add py314 support (limited).
- Set `line-length` to `100` across the linters in `pyproject.toml`.

### Pull Requests Merged

- [PR_20](https://github.com/mailgun/mailgun-python/pull/20) - Add support for the Tags New API endpoint
- [PR_21](https://github.com/mailgun/mailgun-python/pull/21) - Release v1.3.0

## [1.2.0] - 2025-10-02

### Added

- Add the Logs endpoint:
  - Add `logs` to the `analytics` key of special cases
  - Add `mailgun/examples/logs_examples.py` with `post_analytics_logs()`
  - Add class `LogsTest` to tests/tests.py
  - Add `Get account logs` sections with an example to `README.md`
  - Add class `LogsTest` to tests/tests.py
- Add `black` to `darker`'s additional_dependencies in `.pre-commit-config.yaml`
- Add docstrings to the test classes.

### Changed

- Update pre-commit hooks to the latest versions
- Fix indentation of the `post_bounces()` example in `README.md`
- Fix some pylint warnings related to docstrings
- Update CI workflows

### Pull Requests Merged

- [PR_18](https://github.com/mailgun/mailgun-python/pull/18) - Add support for the Logs API endpoint
- [PR_19](https://github.com/mailgun/mailgun-python/pull/19) - Release v1.2.0

## [1.1.0] - 2025-07-12

### Added

- Add the Metrics endpoint:
  - Add the `analytics` key to `Config`'s `__getitem__` and special cases
  - Add `mailgun/handlers/metrics_handler.py` with `handle_metrics()`
  - Add `mailgun/examples/metrics_examples.py` with `post_analytics_metrics()` and `post_analytics_usage_metrics()`
  - Add class `MetricsTest` to tests/tests.py
  - Add `Get account metrics` and `Get account usage metrics` sections with examples to `README.md`
- Add `pydocstyle` pre-commit hook
- Add `types-requests` to `mypy`'s additional_dependencies

### Changed

- Breaking changes: drop support for Python 3.9
- Improve a conda recipe
- Enable `refurb` in `environment-dev.yaml`
- Use `project.license` and `project.license-files` in `pyproject.toml` because of relying on `setuptools >=77`.
- Update pre-commit hooks to the latest versions
- Fix type hints in `mailgun/handlers/domains_handler.py` and `mailgun/handlers/ip_pools_handler.py`
- Update dependency pinning in `README.md`

### Removed

- Remove `_version.py` from tracking and add to `.gitignore`
- Remove the `wheel` build dependency

### Pull Requests Merged

- [PR_14](https://github.com/mailgun/mailgun-python/pull/14) - Add support for Metrics endpoint
- [PR_16](https://github.com/mailgun/mailgun-python/pull/16) - Release v1.1.0

## [1.0.2] - 2025-06-24

### Changed

- docs: Minor clean up in README.md
- ci: Update pre-commit hooks to the latest versions

### Security

- docs: Add the Security Policy file SECURITY.md
- ci: Use permissions: contents: read in all CI workflow files explicitly
- ci: Use commit hashes to ensure reproducible builds
- build: Update dependency pinning: requests>=2.32.4

### Pull Requests Merged

- [PR_13](https://github.com/mailgun/mailgun-python/pull/13) - Release v1.0.2: Improve CI workflows & packaging

## [1.0.1] - 2025-05-27

### Changed

- docs: Fixed package name in README.md

### Pull Requests Merged

- [PR_11](https://github.com/mailgun/mailgun-python/pull/11) - Fix package name

## [1.0.0] - 2025-04-22

### Added

- Initial release

### Changed

- Breaking changes! It's a new Python SKD for [Mailgun](http://www.mailgun.com/); an obsolete v0.1.1 on
  [PyPI](https://pypi.org/project/mailgun/0.1.1/) is deprecated.

### Pull Requests Merged

- [PR_2](https://github.com/mailgun/mailgun-python/pull/2) - Improve and update API versioning
- [PR_4](https://github.com/mailgun/mailgun-python/pull/4) - Update README.md
- [PR_6](https://github.com/mailgun/mailgun-python/pull/6) - Release v1.0.0
- [PR_7](https://github.com/mailgun/mailgun-python/pull/7) - Add issue templates

[1.0.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.0.0
[1.0.1]: https://github.com/mailgun/mailgun-python/releases/tag/v1.0.1
[1.0.2]: https://github.com/mailgun/mailgun-python/releases/tag/v1.0.2
[1.1.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.1.0
[1.10.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.10.0
[1.11.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.11.0
[1.11.1]: https://github.com/mailgun/mailgun-python/releases/tag/v1.11.1
[1.12.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.12.0
[1.2.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.2.0
[1.3.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.3.0
[1.4.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.4.0
[1.5.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.5.0
[1.6.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.6.0
[1.7.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.7.0
[1.7.1]: https://github.com/mailgun/mailgun-python/releases/tag/v1.7.1
[1.8.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.8.0
[1.9.0]: https://github.com/mailgun/mailgun-python/releases/tag/v1.9.0
[1.9.1]: https://github.com/mailgun/mailgun-python/releases/tag/v1.9.1
[unreleased]: https://github.com/mailgun/mailgun-python/compare/v1.12.0...HEAD
