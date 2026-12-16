# Migration Guide

## Upgrading from `v1.11.x` to `v1.12.0`

`v1.12.0` is **backward-compatible** with `v1.11.x` while hardening JSON speedups, free-threaded Python `3.14t` concurrency, type-stub decoupling, and webhook/testing ergonomics.

### Summary of `v1.12.0` Changes (Diataxis Reference)

| Area | Change | Impact / Action Required |
| --- | --- | --- |
| `[speedups]` (`CERT VU#691395`) | `mailgun._json` quarantines `orjson <= 3.13.0` (`MIN_SAFE_ORJSON_VERSION = (3, 13, 1)`) and falls back to stdlib `json`; attested in `security/mailgun.openvex.json`. | No code change. Upgrade to `orjson >= 3.13.1` when available to re-enable the C fast-path. |
| Type Stubs (`.pyi` `httpx2` decoupling) | `mailgun/client.pyi` and `mailgun/endpoints.pyi` decouple `httpx2` imports behind `TYPE_CHECKING` / protocol boundaries. | Sync-only `mypy`/`pyright` users no longer need `httpx2` installed to type-check `Client`. |
| Python `3.14t` Thread Safety | Added thread-safe locking around `_httpx2_cache`, `_endpoint_cache` singleton resolution, and `MockMailgunClient` queues/recordings. | Safe under free-threaded CPython `3.14t` (`--disable-gil`). |
| TLS 1.2+ AEAD & `CWE-22` Hardening | Enforced TLS 1.2+ AEAD cipher/group defaults and tightened `CWE-22` path traversal sanitization. | Ensure custom proxies/servers support TLS 1.2+ AEAD suites. |
| Webhooks (`WebhookEvent`, `parse_webhook_batch`) | Added typed `WebhookEvent` model and `parse_webhook_batch()` helper in `mailgun.webhooks` (re-exported lazily from `mailgun`). | Optional adoption for batch webhook ingestion. |
| Testing (`MockMailgunClient`) | Thread-safe request recording and queued/routed response helpers in `mailgun.testing`. | Drop-in offline testing for sync and async callers. |
| Handler Consolidation | Consolidated shared route/endpoint dispatch and `BaseEndpoint` `retry_policy` handling across handlers. | Transparent to callers; reduces internal surface area. |

### `WebhookEvent` & `parse_webhook_batch` Example

```python
from mailgun import WebhookEvent, parse_webhook_batch

events: list[WebhookEvent] = parse_webhook_batch(
    payload=raw_webhook_payload,
    signing_key=os.environ["MAILGUN_WEBHOOK_SIGNING_KEY"],
)
```

## Upgrading from `v1.10.x` to `v1.11.0`

`v1.11.0` is **backward-compatible** for all synchronous `Client` callers, builders, and `mailgun.security` imports.

### 1. Optional Extras (`[async]` and `[speedups]`)

Starting in `v1.11.0`, `httpx2 >= 2.7.0` is an **optional** dependency instead of a mandatory base requirement, and `orjson >= 3.10.0` is available as an optional JSON fast-path:

- **Sync-only callers (`Client`):**

  ```bash
  pip install mailgun
  ```

  Works with only `requests` installed (also unblocking `conda` and minimal container installs).

- **Async callers (`AsyncClient` / `AsyncEndpoint`):**

  ```bash
  pip install "mailgun[async]"
  ```

  If `AsyncClient` is instantiated without `httpx2` installed, it raises an `ImportError` with installation instructions.

- **Optional JSON speedups (`orjson`):**

  ```bash
  pip install "mailgun[speedups]"
  # Or install async + speedups + pydantic/fastapi together:
  pip install "mailgun[all]"
  ```

  `mailgun._json` automatically accelerates JSON serialization/deserialization when `orjson` is present and transparently falls back to the Python standard library `json` module when absent or on edge-case payloads (such as integers exceeding 64 bits).

### 2. Transport Defaults (`trust_env=False`, `user_agent`, `warn_unclosed`)

- **Isolated Proxy/Netrc Environment (`trust_env=False`):**
  Both `Client` and `AsyncClient` now default to `trust_env=False` so ambient `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, and `.netrc` environment settings are not inherited implicitly. Pass `trust_env=True` explicitly if your environment requires them:
  ```python
  with Client(auth=("api", "key"), trust_env=True) as client:
      ...
  ```
- **Custom User-Agent Prefix (`user_agent`):**
  Pass `user_agent="my-service/1.0"` to `Client`, `AsyncClient`, or `Config` to prepend a CRLF-validated application prefix to the SDK `User-Agent` header.
- **Unclosed Client Leak Warnings (`warn_unclosed=True`):**
  Both `Client` and `AsyncClient` attach a `weakref.finalize` guard by default that emits a `ResourceWarning` if a client is garbage-collected without exiting a context manager (`with` / `async with`) or calling `.close()` / `.aclose()`. Pass `warn_unclosed=False` if you intentionally manage short-lived clients without explicit teardown.

### 3. Stream-Rewind Retry Safety

When `files` contains seekable file-like streams, `Endpoint` and `AsyncEndpoint` snapshot each stream's initial offset before the first attempt and rewind back to that offset before every retry attempt. If an unseekable stream (`seekable() == False` or missing `seek()`/`tell()`) is attached, retries are skipped automatically to prevent sending truncated or corrupted multipart bodies.

### 4. New Testing & Webhook Helpers

- **Offline Unit Testing (`mailgun.testing`):**
  ```python
  from mailgun import MockMailgunClient

  with MockMailgunClient() as client:
      client.messages.create(domain="example.com", data={"to": "user@example.com"})
      assert len(client.sent_requests) == 1
  ```
- **Webhook Verification (`mailgun.webhooks`):**
  ```python
  from mailgun import parse_webhook_event, verify_webhook_payload
  ```
  All existing `mailgun.security.SecurityGuard.verify_webhook` calls remain unchanged.

### 5. Restored Exports & 265-Path OpenAPI 3.1 Parity (`v1`–`v5`)

- `DeliverabilityError` is now exported directly from `mailgun` (`from mailgun import DeliverabilityError`).
- `mailgun._httpx_compat.HAS_HTTPX2` is available for runtime capability checks.
- Multi-word underscore routes (`preview_v2_*`, `reputationanalytics_v2_*`, `ip_pools_*`, `dynamic_pools_*`, `ip_warmups_*`, `ip_whitelist_*`, `maverick_score_*`), `bounce_classification` JSON headers, and `address` validation routes now resolve accurately.
- Expanded `v1`–`v5` OpenAPI 3.1 route coverage includes:
  - **InboxReady & HBLs (`v1` / `v4`):** `inboxready_ip_addresses`, `monitoring_hbls`, `monitoring_hbls_events`, `reputationanalytics_gpt_domains_list`, `inspect_links_html_validate`, `inspect_images_html_validate`, `inbox_seedlists_filters`, `inbox_results_filters`, and `seedlists`/`results`/`sharing` path interpolation.
  - **v4 Domains & DKIM/DMARC (`v1` / `v4`):** `domains_v4`, `domains_v4_verify`, `domains_authority_keys`, `dkim_management_rotation`, `dkim_management_rotate`, `dmarc_domains`, `dmarc_records`, `dmarc_referral`, `dmarc_setup`.
  - **v1 & v3 Dynamic Pools:** `dynamic_pools_v1_domains`, `dynamic_pools_domains_preview`, `dynamic_pools_domains_history`, `dynamic_pools_domains_override`, `dynamic_pools_history`, `domains_dynamic_pools_assignable`, `domains_all_dynamic_pools_enroll`.
  - **v2 Thresholds & v1 Alerts:** `thresholds_v2_limits`, `thresholds_v2_limits_primary`, `alerts_settings_webhooks_signing_key`, and `alerts_*`.
  - **Templates Copy & Rename (`v3`):** `copy=True` (`/copy`), `new_template_name=...` (`/rename/{new_template_name}`), and `version_name` / `new_version_name` aliases in `handle_templates`.
