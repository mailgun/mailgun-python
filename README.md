# Mailgun Python SDK

[![PyPI version](https://img.shields.io/pypi/v/mailgun.svg)](https://pypi.org/project/mailgun/)
[![GitHub release](https://img.shields.io/github/v/release/mailgun/mailgun-python.svg)](https://github.com/mailgun/mailgun-python/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/mailgun/mailgun-python/commit_checks.yaml?branch=main&label=CI)](https://github.com/mailgun/mailgun-python/actions/workflows/commit_checks.yaml)
[![Python Versions](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14%20%7C%203.15-blue.svg)](#compatibility)
[![License](https://img.shields.io/github/license/mailgun/mailgun-python.svg)](#license)
[![PyPI Downloads](https://img.shields.io/pypi/dm/mailgun.svg)](https://pypi.org/project/mailgun/)
[![GitHub Stars](https://img.shields.io/github/stars/mailgun/mailgun-python.svg)](https://github.com/mailgun/mailgun-python/stargazers)
[![GitHub Issues](https://img.shields.io/github/issues/mailgun/mailgun-python.svg)](https://github.com/mailgun/mailgun-python/issues)
[![GitHub Pull Requests](https://img.shields.io/github/issues-pr/mailgun/mailgun-python.svg)](https://github.com/mailgun/mailgun-python/pulls)

[![Quick Start](https://img.shields.io/badge/Quick%20Start-Sync%20%26%20Async-0ea5e9.svg)](#quick-start)
[![Async Client](https://img.shields.io/badge/Async%20Client-httpx2%20HTTP%2F2-0284c7.svg)](#asyncclient)
[![Security](https://img.shields.io/badge/Security-TLS%201.2%2B%20%26%20SpamGuard-16a34a.svg)](#security)
[![Typing](https://img.shields.io/badge/Typing-PEP%20561%20Strict-2563eb.svg)](#type-hinting)
[![Schemas](https://img.shields.io/badge/Schemas-Pydantic%20v2%20%26%20FastAPI-7c3aed.svg)](#strict-typed-schemas-mailgunext)
[![Testing](https://img.shields.io/badge/Testing-MockClient%20%26%20Webhooks-0d9488.svg)](#pip-install)
[![Performance](https://img.shields.io/badge/Performance-Slotted%20Core-ea580c.svg)](#ide-autocompletion--dx)
[![OpenAPI](https://img.shields.io/badge/OpenAPI-265%20Paths%20%2F%20411%20Ops-4f46e5.svg)](#validations--optimize-apis)

Welcome to the official Python SDK for [Mailgun](http://www.mailgun.com/)!

Check out all the resources and Python code examples in the official
[Mailgun Documentation](https://documentation.mailgun.com).

```bash
pip install mailgun
```

```python
import os
from mailgun import Client

with Client(auth=("api", os.environ["APIKEY"])) as client:
    resp = client.messages.create(
        domain=os.environ["DOMAIN"],
        data={"from": "me@example.com", "to": "you@example.com", "subject": "Hi", "text": "Hello!"},
    )
```

## Table of contents

- [Mailgun Python SDK](#mailgun-python-sdk)
  - [Table of contents](#table-of-contents)
  - [Compatibility](#compatibility)
  - [Requirements](#requirements)
    - [Build backend dependencies](#build-backend-dependencies)
    - [Runtime dependencies](#runtime-dependencies)
    - [Test dependencies](#test-dependencies)
  - [Installation](#installation)
    - [pip install](#pip-install)
      - [git clone & pip install locally](#git-clone--pip-install-locally)
      - [conda & make](#conda--make)
    - [For development](#for-development)
      - [Using conda](#using-conda)
  - [Overview](#overview)
    - [Base URL](#base-url)
    - [Authentication](#authentication)
  - [Quick Start](#quick-start)
    - [Synchronous Client](#synchronous-client)
    - [AsyncClient](#asyncclient)
  - [Usage](#usage)
    - [Logging Debugging and Secure Redaction](#logging-debugging-and-secure-redaction)
    - [Client Configuration & Transport Hardening](#client-configuration--transport-hardening)
    - [Timeout Configuration](#timeout-configuration)
    - [Exactly-Once Delivery & Retry Policies](#exactly-once-delivery--retry-policies)
    - [API Response Codes](#api-response-codes)
    - [IDE Autocompletion & DX](#ide-autocompletion--dx)
    - [Zero-Leak Development Mode](#zero-leak-development-mode)
    - [Strict Payload Schemas](#strict-payload-schemas)
    - [Strict Typed Schemas (mailgun.ext)](#strict-typed-schemas-mailgunext)
    - [Memory-Safe Attachments (ChunkedStreamer)](#memory-safe-attachments-chunkedstreamer)
    - [Fluent Message Builder](#fluent-message-builder)
    - [Streaming Pagination](#streaming-pagination)
    - [Readiness Probe](#readiness-probe)
  - [API Reference](#api-reference)
    - [Full list of examples](#full-list-of-examples)
    - [Messages](#messages)
      - [Send an email](#send-an-email)
      - [Send an email with advanced parameters (Tags, Testmode, STO)](#send-an-email-with-advanced-parameters-tags-testmode-sto)
      - [Send an email with attachments](#send-an-email-with-attachments)
      - [Send a scheduled message](#send-a-scheduled-message)
    - [Domains](#domains)
      - [Get domains](#get-domains)
      - [Get domains with filters](#get-domains-with-filters)
      - [Get domains details](#get-domains-details)
      - [Create a domain](#create-a-domain)
      - [Update a domain](#update-a-domain)
      - [Domain connections](#domain-connections)
      - [Domain keys](#domain-keys)
        - [List keys for all domains](#list-keys-for-all-domains)
        - [Create a domain key](#create-a-domain-key)
        - [Update DKIM authority](#update-dkim-authority)
      - [Domain Tracking](#domain-tracking)
        - [Get tracking settings](#get-tracking-settings)
    - [Webhooks](#webhooks)
      - [Create a webhook (v4 Multi-Event)](#create-a-webhook-v4-multi-event)
      - [Get all webhooks](#get-all-webhooks)
      - [Create Account-Level Webhooks (v1)](#create-account-level-webhooks-v1)
    - [Events](#events)
      - [Retrieves a paginated list of events](#retrieves-a-paginated-list-of-events)
      - [Get events by recipient](#get-events-by-recipient)
    - [Bounce Classification](#bounce-classification)
      - [List statistic v2](#list-statistic-v2)
    - [Tags New](#tags-new)
      - [Get account tags](#get-account-tags)
      - [Update account tag](#update-account-tag)
      - [Post query to list account tags or search for single tag](#post-query-to-list-account-tags-or-search-for-single-tag)
      - [Delete account tag](#delete-account-tag)
      - [Get account tag limit information](#get-account-tag-limit-information)
    - [Metrics & Logs](#metrics--logs)
      - [List Logs](#list-logs)
      - [Get account metrics](#get-account-metrics)
      - [Get account usage metrics](#get-account-usage-metrics)
    - [Suppressions](#suppressions)
      - [Bounces](#bounces)
        - [Create bounces](#create-bounces)
      - [Unsubscribe](#unsubscribe)
        - [View all unsubscribes](#view-all-unsubscribes)
        - [Import list of unsubscribes](#import-list-of-unsubscribes)
      - [Complaints](#complaints)
        - [Add complaints](#add-complaints)
        - [Import list of complaints](#import-list-of-complaints)
      - [Whitelists](#whitelists)
        - [Delete all whitelists](#delete-all-whitelists)
    - [Routes](#routes)
      - [Create a route](#create-a-route)
      - [Get a route by id](#get-a-route-by-id)
    - [Mailing Lists](#mailing-lists)
      - [Create a mailing list](#create-a-mailing-list)
      - [Get mailing lists members](#get-mailing-lists-members)
      - [Delete mailing lists address](#delete-mailing-lists-address)
    - [Templates](#templates)
      - [Get templates](#get-templates)
      - [Update a template](#update-a-template)
      - [Create a new template version](#create-a-new-template-version)
      - [Get all template's versions](#get-all-templates-versions)
    - [IP Pools](#ip-pools)
      - [Edit DIPP](#edit-dipp)
      - [Link an IP pool](#link-an-ip-pool)
    - [IPs](#ips)
      - [List account IPs](#list-account-ips)
      - [Delete a domain's IP](#delete-a-domains-ip)
    - [Keys](#keys)
      - [List Mailgun API keys](#list-mailgun-api-keys)
      - [Create Mailgun API key](#create-mailgun-api-key)
    - [Credentials](#credentials)
      - [List Mailgun SMTP credential metadata for a given domain](#list-mailgun-smtp-credential-metadata-for-a-given-domain)
      - [Create Mailgun SMTP credentials for a given domain](#create-mailgun-smtp-credentials-for-a-given-domain)
    - [Users](#users)
      - [Get users on an account](#get-users-on-an-account)
      - [Get a user's details](#get-a-users-details)
    - [Validations & Optimize APIs](#validations--optimize-apis)
      - [Email validation](#email-validation)
        - [Create a single validation](#create-a-single-validation)
        - [Validate an email address](#validate-an-email-address)
      - [Inbox placement](#inbox-placement)
        - [Get all inbox](#get-all-inbox)
        - [Fetch InboxReady placement tests](#fetch-inboxready-placement-tests)
  - [Deprecation Warnings](#deprecation-warnings)
  - [Type Hinting](#type-hinting)
  - [License](#license)
  - [Contribute](#contribute)
  - [Security](#security)
    - [Enterprise Security Audit Hooks (PEP 578)](#enterprise-security-audit-hooks-pep-578)
    - [Pre-Flight Delivery Validation (SpamGuard)](#pre-flight-delivery-validation-spamguard)
    - [Verification & Quality Gates](#verification--quality-gates)
  - [Contributors](#contributors)

## Compatibility

This SDK is compatible with Python **3.11+**. It is tested up to 3.14 (including), with experimental Python 3.15 CI verification.
It guarantees cross-platform compatibility across Linux (`x86_64` and `ubuntu-24.04-arm`), macOS, and Windows (`x86_64` and `windows-11-arm`).

## Requirements

### Build backend dependencies

To build the `mailgun` package from source, install `setuptools >=77.0.0` and `setuptools-scm >=8.0`.

### Runtime dependencies

At runtime the package requires `requests >=2.33.0`. Optional extras include:

- `[async]`: `httpx2 >=2.7.0` for `AsyncClient` / `AsyncEndpoint`.
- `[speedups]`: Temporarily empty (`orjson <=3.13.0` is quarantined per CERT VU#691395; `MIN_SAFE_ORJSON_VERSION = (3, 13, 1)` falls back transparently to stdlib `json`).
- `[pydantic]`: `pydantic >=2.13.4` for `mailgun.ext.pydantic` (`SendMessageSchema`).
- `[fastapi]`: `fastapi >=0.100.0` (plus `pydantic >=2.13.4`) for FastAPI webhook/schema integration.
- `[all]`: installs `[async]`, `[pydantic]`, and `[fastapi]` (`[speedups]` is temporarily empty and omitted during the `orjson <=3.13.0` quarantine).

### Test dependencies

Offline suites (`make test`, `test-unit`, `test-contracts`) require `pytest >=9.0.3`, `pytest-asyncio`, and `responses` without API credentials. Live integration suites (`make test-integration`) also require the environment variables in [Authentication](#authentication).

## Installation

### pip install

Use the below command to install the Mailgun SDK for Python (synchronous `Client`):

```bash
pip install mailgun
```

To enable `AsyncClient` (`httpx2` HTTP/2 transport) or install optional extras (`[speedups]` currently installs no extra package while `orjson <=3.13.0` is quarantined per CERT VU#691395 with automatic stdlib `json` fallback):

```bash
pip install "mailgun[async]"
pip install "mailgun[pydantic]"
pip install "mailgun[fastapi]"
pip install "mailgun[all]"
# [speedups] is temporarily empty and installs no extra package
pip install "mailgun[speedups]"
```

For offline unit testing and webhook verification helpers, import `MockMailgunClient` (`mailgun.testing`) and `verify_webhook_payload` / `parse_webhook_event` (`mailgun.webhooks`) directly from `mailgun` (loaded lazily via PEP 562). See [MIGRATION.md](MIGRATION.md) for `v1.10.x` -> `v1.11.0` and `v1.12.0` details.

#### git clone & pip install locally

Use the below code to install it locally by cloning this repository:

```bash
git clone https://github.com/mailgun/mailgun-python
cd mailgun-python

pip install .
```

#### conda & make

Install into your active Python environment with `make install`, or create the `mailgun-dev` Conda environment (`CONDA_ENV_NAME ?= mailgun-dev`) and install there with `make environment`:

```bash
# Install into the active Python environment
make install

# Or create and install into the 'mailgun-dev' Conda environment
make environment
conda activate mailgun-dev
```

### For development

#### Using conda

On Linux or macOS:

```bash
git clone https://github.com/mailgun/mailgun-python
cd mailgun-python
```

- Minimal Conda setup (`environment.yaml`, creates `mailgun-dev`):

```bash
make dev
conda activate mailgun-dev
```

- Full Conda setup (`environment-dev.yaml`, creates `mailgun-dev` and installs `pre-commit` hooks):

```bash
make dev-full
conda activate mailgun-dev
```

## Overview

The Mailgun API is part of the Sinch family and enables you to send, track, and receive email effortlessly.

### Base URL

All API calls referenced in our documentation start with a base URL. The Mailgun API has regional endpoints.

If you are using a proxy or a regional endpoint (such as the EU infrastructure), you can configure a custom `api_url` during initialization.

Ensure you pass the correct Base URL to your client configuration:

**US**: `https://api.mailgun.net` (**Default**)

**EU**: `https://api.eu.mailgun.net`

**⚠️ Important:** The `api_url` parameter must strictly be the **base host only** (e.g., `https://api.eu.mailgun.net`). Do **not** append API version paths (like `/v3` or `/v4`) to this string. The SDK's data-driven routing engine automatically appends the correct, endpoint-specific API version under the hood.

### Authentication

Authenticate your Client using a tuple of `("api", "YOUR_API_KEY")`. Find your API key in the [Mailgun Control Panel](https://app.mailgun.com/settings/api_security).

To run tests and examples please use virtualenv or conda environment with next environment variables:

```bash
export APIKEY="API_KEY"  # pragma: allowlist secret
export DOMAIN="DOMAIN_NAME"
export MESSAGES_FROM="Name Surname <mailgun@domain_name>"
export MESSAGES_TO="Name Surname <username@example.com>"
export MESSAGES_CC="Name Surname <username2@example.com>"
export DOMAINS_DEDICATED_IP="127.0.0.1"
export MAILLIST_ADDRESS="everyone@mailgun.domain.com"
export VALIDATION_ADDRESS_1="test1@example.com"
export VALIDATION_ADDRESS_2="test2@example"
export MAILGUN_EMAIL="username@example.com"
export USER_ID="123456789012345678901234"
export USER_NAME="Name Surname"
export ROLE="admin"
```

## Quick Start

Synchronous and Asynchronous Clients.

### Synchronous Client

#### Client Lifecycle & Resource Management

Initialize your [Mailgun](http://www.mailgun.com/) client.

**The Simple Variant (Backward Compatible)**
For simple scripts, lambdas, or single-request apps, you can initialize and use the client directly. Python's garbage collector will eventually clean up the connection.

```python
import os
from mailgun import Client

client = Client(auth=("api", os.environ["APIKEY"]))
client.messages.create(domain="your-domain.com", data={"to": "user@example.com"})
```

> [!WARNING]
> If you are running long-lived applications (like Celery workers, web servers, or high-volume loops), repeatedly initializing the `Client` without closing it can lead to socket leaks (`Too many open files`).
> For production applications, *always use the client as a Context Manager* (`with`) or explicitly call `client.close()`. This ensures deterministic release of TCP connection pools.

**The Recommended Variant (Context Manager)**

Initialize your Mailgun client using the with context manager to ensure connection pooling (`requests.Session`) and underlying socket descriptors are gracefully torn down:

```python
import os
from mailgun import Client

# Sockets are safely managed and closed automatically
with Client(auth=("api", os.environ["APIKEY"])) as client:
    response = client.messages.create(
        domain=os.environ["DOMAIN"],
        data={
            "from": os.environ["MESSAGES_FROM"],
            "to": [os.environ["MESSAGES_TO"]],
            "subject": "Hello from Mailgun Python SDK",
            "text": "Testing some Mailgun awesomeness!",
        },
    )
    print(response.status_code)
    print(response.json())
```

### AsyncClient

SDK provides native async version of the client to use in asynchronous applications. The `AsyncClient` offers the same functionality as the sync client but with non-blocking I/O, making it ideal for concurrent operations and integration with asyncio-based applications.

```python
import asyncio
import os
from mailgun import AsyncClient


async def main():
    # BEST PRACTICE: Use the async context manager for safe connection pooling
    # and automatic socket teardown.
    async with AsyncClient(auth=("api", os.environ["APIKEY"])) as client:
        response = await client.messages.create(
            domain=os.environ["DOMAIN"],
            data={
                "from": "Excited User <mailgun@YOUR_DOMAIN_NAME>",
                "to": ["bar@example.com"],
                "subject": "Hello from Async!",
                "text": "Testing Mailgun asynchronously!",
            },
        )
        print(response.json())


if __name__ == "__main__":
    asyncio.run(main())
```

## Usage

For detailed examples of all available methods, parameters, and use cases, refer to the [mailgun/examples](mailgun/examples) section. All examples can be adapted to async by using `AsyncClient` and adding `await` to method calls.

### Logging, Debugging, and Secure Redaction

The Mailgun SDK uses standard Python logging. To aid in debugging, you can enable `DEBUG` or `INFO` logs.

**Built-in Security:** The SDK includes a native `RedactingFilter`.
You can stream these logs to your centralized monitoring systems (Splunk, Datadog, ELK) knowing that all private `api-keys`, `pubkeys`, and webhook signing secrets are automatically scrubbed and replaced with `[REDACTED]`.

To enable detailed logging in your application, configure the logger before initializing the client:

```python
import logging
import os
from mailgun import Client

# Enable DEBUG level for the Mailgun SDK logger
logging.getLogger("mailgun.client").setLevel(logging.DEBUG)

# Configure the basic console output (if not already configured in your app)
logging.basicConfig(format="%(levelname)s - %(name)s - %(message)s")

# Now, any API errors or requests will be printed to your console
with Client(auth=("api", "key-super-secret-12345")) as client:
    # API keys will be redacted:
    # "Sending request to https://api.mailgun.net/v3/example.com/domains with auth ('api', 'key-[REDACTED]')"
    client.domains.get(domain=os.environ["DOMAIN"])
```

### Client Configuration & Transport Hardening

Both `Client` and `AsyncClient` expose security and lifecycle controls via keyword-only parameters:

- **`trust_env: bool = False`**: Isolated by default so ambient `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, or `.netrc` settings are not inherited unexpectedly. Pass `trust_env=True` to opt in to environment proxy/.netrc resolution.
- **`user_agent: str | None = None`**: Prepends a CRLF-validated custom prefix to the SDK `User-Agent` header.
- **`warn_unclosed: bool = True`**: Registers a `weakref.finalize` guard that emits a `ResourceWarning` if the client is garbage-collected without calling `.close()` / `.aclose()` or exiting a context manager. Pass `warn_unclosed=False` to disable.
- **`ssl_context: ssl.SSLContext | None = None` (NSA Dec 2026 PQC / P-384 TLS Hardening)**: Both clients enforce TLS 1.2+ and prefer post-quantum hybrid key exchange and P-384+ curves via `SecurityGuard.create_tls_context(ca_bundle=..., allow_256bit_ecc=...)` (or `MAILGUN_TLS_STRICT_PQC=1` to disallow 256-bit ECC).

```python
import os
from mailgun import Client

with Client(
    auth=("api", os.environ["APIKEY"]),
    trust_env=False,
    user_agent="billing-worker/2.1",
    warn_unclosed=True,
) as client:
    client.domains.get()
```

### Timeout Configuration

By default, the SDK relies on the underlying HTTP client's standard timeouts. To prevent uncontrolled resource consumption (CWE-400) in high-throughput production environments, you can enforce strict global timeouts.

Timeouts can be passed as a single `float` (seconds for both connect and read) or a tuple (connect_timeout, read_timeout).
Timeouts are strictly validated against `float` overflow and capped at 300 seconds to prevent thread starvation.

```python
import os
from mailgun import Client

# 3.5 seconds to connect, 15 seconds to wait for the server response
with Client(auth=("api", "your-key"), timeout=(3.5, 15.0)) as client:
    # Execute safely timed API calls here
    client.domains.get(domain=os.environ["DOMAIN"])
```

### Exactly-Once Delivery & Retry Policies

Configure resilient retries using exponential backoff and jitter alongside `IdempotencyGuard` to prevent duplicate billing during transient partitions. When uploading attachments via `files`, the SDK automatically snapshots seekable stream offsets and rewinds them before each retry; requests with unseekable streams skip retries to prevent truncated multipart payloads:

```python
import os
import uuid
from mailgun.client import Client
from mailgun.config import RetryPolicy

# Configure 3 retries, a 1.0s base delay, a 10.0s max cap, and respect 429 Retry-After headers
custom_retry = RetryPolicy(max_retries=3, base_delay=1.0, max_delay=10.0, respect_retry_after=True)

with Client(auth=("api", "your-api-key"), retry_policy=custom_retry) as client:
    # Generate a unique idempotency key for this specific transaction
    headers = {"Idempotency-Key": str(uuid.uuid4())}

    # If the network fails, the SDK will safely back off and retry.
    # IdempotencyGuard ensures retries won't result in duplicate emails to the user
    client.messages.create(
        domain=os.environ["DOMAIN"],
        data={"to": "user@example.com", "subject": "Payment Receipt", "text": "Hello World!"},
        headers=headers,
    )
```

### API Response Codes

All of Mailgun's HTTP response codes follow standard HTTP definitions. For some additional information and
troubleshooting steps, please see below.

**400** - Bad Request (e.g., missing parameter). Will typically contain a JSON response with a "message" key which contains a human-readable message / action
to interpret.

**401/403** - Auth error or access denied. Please ensure your API key is correct and that you are part of a group that has
access to the desired resource.

**404** - Resource not found. NOTE: this one can be temporal as our system is an eventually-consistent system but
requires diligence. If a JSON response is missing for a 404 - that's usually a sign that there was a mistake in the API
request, such as a non-existing endpoint.

**429** - Rate limit exceeded. Mailgun does have rate limits in place to protect our system. The SDK automatically retries these using Exponential Backoff. In the unlikely case you encounter them and need them raised, please reach out to our support team.

**500/502/503** - Internal Error on the Mailgun side. The SDK automatically retries these using Exponential Backoff.
If the issue persists, please reach out to our support team.

### IDE Autocompletion & DX

`Client` and `AsyncClient` use a dynamic routing engine optimized for developer experience (DX).

- **Introspection**: Calling `dir(client)` or using autocomplete in IDEs like VS Code or PyCharm will automatically expose all available API endpoints (e.g., `client.messages`, `client.domains`, `client.bounces`). Internal configuration and state properties (`client.config`, `client.auth`) are strictly isolated from dynamic endpoint dispatching.
- **Security Guardrails**: If you accidentally print the client instance or an exception traceback occurs in your CI/CD logs, your API key is strictly redacted from memory dumps: (`'api', '***REDACTED***'`).
- **Performance**: JSON payloads are automatically minified before transit to save bandwidth on large batch requests, and internal route resolution is heavily cached in memory.

### Zero-Leak Development Mode

During local development and automated CI/CD test runs, you can instantiate the client in dry-run mode to completely intercept and mock outbound network requests:

```python
import os
from mailgun import Client

# dry_run=True intercepts the network call and prevents actual delivery.
# Network requests will be skipped, returning a synthetic 200 OK MockResponse
with Client(auth=("api", "API_KEY"), dry_run=True) as client:
    client.messages.create(
        domain=os.environ["DOMAIN"],
        data={"from": "test@test.com", "to": "user@test.com"},
    )
```

Key Behaviors in `dry_run` Mode:

- Local payload checks (like strict minification and JSON serialization) still execute.
- Security sanitization and path segment rules still execute.
- Deprecation warnings will still be raised if you use an outdated endpoint.
- `sys.audit` events and standard `logging` messages are still emitted, clearly marked with `DRY RUN: Intercepting sync/async <METHOD> request to ...`.

### Strict Payload Schemas

If you prefer to build your own dictionaries instead of using the builder, you can opt in to `TypedDict` schemas for full IDE autocomplete and `mypy` compile-time safety.

```python
from mailgun import Client
from mailgun.types import SendMessagePayload

my_data: SendMessagePayload = {
    "from": "admin@domain.com",
    "to": ["user@example.com"],
    "subject": "Strictly Typed Request",
}

with Client(auth=("api", "key")) as client:
    client.messages.create(domain="domain.com", data=my_data)
```

### Strict Typed Schemas (mailgun.ext)

For enterprise applications using frameworks like FastAPI or Django, you can import strict typed dictionaries and Pydantic models from `mailgun.ext.pydantic` to validate input payloads at system boundaries:

```python
from mailgun.ext.pydantic.models import SendMessageSchema
from pydantic import ValidationError

try:
    valid_payload = SendMessageSchema(
        from_="admin@company.com",
        to=["user@example.com"],
        subject="Weekly Report",
        text="Here is your report.",
    )
    print("✅ Valid payload passed validation!")
    print(f"Data: {valid_payload.to_mailgun_payload()}")
except ValidationError as e:
    print(f"❌ Payload validation failed: {e}")
```

**Strict Payload Validation (Pydantic & FastAPI)**:

This enables "Fail-Fast" local validation and perfectly integrates with frameworks like FastAPI.

First, ensure you have installed the optional dependencies: `pip install mailgun[fastapi]`

```python
from fastapi import FastAPI, Depends
from mailgun.client import AsyncClient
from mailgun.ext.pydantic.models import SendMessageSchema

app = FastAPI()


# Dependency to manage the connection pool safely
async def get_mailgun_client():
    async with AsyncClient(auth=("api", "your-api-key")) as client:
        yield client


@app.post("/send-email")
async def send_email(
    payload: SendMessageSchema,  # Pydantic instantly validates incoming JSON
    mailgun_client: AsyncClient = Depends(get_mailgun_client),
):
    # .model_dump(by_alias=True) ensures keys like 'from_' map safely to 'from'
    clean_data = payload.model_dump(by_alias=True, exclude_none=True)

    response = await mailgun_client.messages.create(domain="your-domain.com", data=clean_data)
    return response.json()
```

### Memory-Safe Attachments (ChunkedStreamer)

When sending massive attachments or processing large file exports, use the `ChunkedStreamer` utility to stream data in 512KB chunks, preventing out-of-memory (OOM) errors in resource-constrained environments or serverless functions:

```python
import os

from mailgun.builders import MailgunMessageBuilder
from mailgun.client import AsyncClient, Client

API_KEY: str = os.environ.get("APIKEY", "")
DOMAIN: str = os.environ.get("DOMAIN", "")
MESSAGES_TO = os.environ.get("MESSAGES_TO") or f"success@{DOMAIN}"

test_file = "large_report.pdf"
with open(test_file, "wb") as f:
    f.write(os.urandom(20 * 1024 * 1024))

try:
    payload, files = (
        MailgunMessageBuilder(f"mailgun@{DOMAIN}")
        .add_recipient(MESSAGES_TO)
        .set_subject("Monthly Enterprise Report")
        .set_text("Here is the 20MB data export.")
        .attach_stream(test_file)
        .build()
    )

    # If the network is slow, increase read/write timeout to 300 sec,
    # but keep 10 sec for connection timeout.
    custom_timeout = (10.0, 300.0)

    with Client(auth=("api", API_KEY), timeout=custom_timeout) as client:
        req = client.messages.create(domain=DOMAIN, data=payload, files=files)
        print("Success:", req.json())

finally:
    if os.path.exists(test_file):
        os.remove(test_file)
```

### Fluent Message Builder

Constructing complex multipart emails with custom variables (`v:`), custom headers (`h:`), and tracking options (`o:`) can be error-prone. The `MailgunMessageBuilder` abstracts this away while providing automatic security guardrails against massive file attachments (OOM) and Path Traversal (CWE-22).

```python
from mailgun import Client
from mailgun.builders import MailgunMessageBuilder

# Construct a complex email using the fluent interface
with Client(auth=("api", "your-api-key")) as client:
    payload, files = (
        MailgunMessageBuilder("support@yourdomain.com")
        .add_recipient("customer@example.com")
        .set_subject("Your Invoice")
        .set_text("Please find your invoice attached.")
        .add_custom_variable("invoice_id", 1234)  # Translates to "v:invoice_id"
        .add_custom_header("Reply-To", "billing@...")  # Translates to "h:Reply-To"
        .attach_file("/tmp/invoice_1234.pdf", safe_base_dir="/tmp/")  # Path Traversal guardrail
        # Define short, human-readable aliases for complex local file paths
        .attach_inline("assets/logos/logo_v2_final.png", cid="company_logo")
        .attach_inline("assets/signatures/ceo_sign.png", cid="ceo_signature")
        .set_html(
            """
            <html>
                <body>
                    <img src="cid:company_logo" alt="Company Logo"/><br/>
                    <p>Hello! Thank you for choosing us.</p><br/>
                    <img src="cid:ceo_signature" alt="CEO Signature"/>
                </body>
            </html>
            """
        )
        .build()
    )

    client.messages.create(domain="yourdomain.com", data=payload, files=files)
```

### Streaming Pagination

For endpoints that return massive datasets (like Events, Bounces, or Suppressions), loading all pages into memory can cause latency spikes or Out-of-Memory crashes.
The `.stream()` method handles cursor-based pagination invisibly under the hood, yielding one item at a time.

```python
from mailgun import Client

with Client(auth=("api", "key")) as client:
    # Safely iterate through millions of events with a flat memory footprint
    for event in client.events.stream(domain="yourdomain.com", filters={"event": "bounced"}):
        print(f"Bounced: {event['recipient']}")
```

### Readiness Probe

```python
import sys
import os
from mailgun import Client

api_key = os.environ.get("MAILGUN_API_KEY")

with Client(auth=("api", api_key)) as client:
    if client.ping():
        print("Status: Healthy")
        sys.exit(0)  # Exit code 0 indicates success
    else:
        print("Status: Unhealthy")
        sys.exit(1)  # Exit code 1 triggers container restart/unready state
```

## API Reference

### Full list of examples

> [!IMPORTANT]
> This is a full list of [mailgun/examples](mailgun/examples).

### Messages

#### Send an email

Pass the components of the messages such as `To`, `From`, `Subject`, `HTML` and text parts, attachments, etc. Mailgun will build
a MIME representation of the message and send it. To send a message, provide one of the following
parameters: `'text'`, `'html'`, `'amp-html'` or `'template'`.

```python
import os
from mailgun import Client

data = {
    "from": "test@test.com",
    "to": "recipient@example.com",
    "subject": "Hello from python!",
    "text": "Hello world!",
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.messages.create(domain=os.environ["DOMAIN"], data=data)
```

#### Send an email with advanced parameters (Tags, Testmode, STO)

Because the SDK maps kwargs directly to the payload, it inherently supports all advanced Mailgun features without needing SDK updates. You can easily add custom variables (`v:`), options (`o:`), and Send Time Optimization (STO) directly to your data dictionary.

```python
import os
from mailgun import Client

data = {
    "from": "Excited User <mailgun@my-domain.com>",
    "to": ["recipient1@example.com", "recipient2@example.com"],
    "subject": "Advanced Mailgun Features",
    "text": "Testing out tags, custom variables, and testmode!",
    "o:tag": ["async-integration-test", "httpx2-sdk"],  # Multiple tags
    "o:testmode": "yes",  # Validates payload without actually sending
    "o:deliverytime-optimize-period": "24h",  # Send Time Optimization
    "v:my-custom-id": "USER-12345",  # Custom user-defined variable
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.messages.create(domain=os.environ["DOMAIN"], data=data)
```

#### Send an email with attachments

It is strongly recommended that you open files in binary mode (`read_bytes()`).

```python
import os
from pathlib import Path
from mailgun import Client

with Client(auth=("api", os.environ["APIKEY"])) as client:
    files = [("attachment", ("report.pdf", Path("report.pdf").read_bytes()))]
    # Assuming `data` is predefined like in the previous example
    req = client.messages.create(domain=os.environ["DOMAIN"], data=data, files=files)
```

#### Send a scheduled message

```python
import os
from mailgun import Client


def post_scheduled() -> None:
    # Scheduled message
    domain: str = os.environ["DOMAIN"]
    data = {
        "from": os.environ["MESSAGES_FROM"],
        "to": os.environ["MESSAGES_TO"],
        "cc": os.environ["MESSAGES_CC"],
        "subject": "Hello Vasyl Bodaj",
        "html": "<html><body>Hello!</body></html>",
        "o:deliverytime": "Thu Jan 28 2021 14:00:03 EST",
    }

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        req = client.messages.create(data=data, domain=domain)
        print(req.json())
```

#### Send a MIME message

When using the `.mimemessage` endpoint, Mailgun strictly requires the payload to be sent as `multipart/form-data`. In Python, you trigger this by passing the raw MIME string via the files parameter, assigning it to the `"message"` key.

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

mime_string = (
    "From: sender@example.com\n"
    "To: recipient@example.com\n"
    "Subject: MIME Test\n"
    "Content-Type: text/plain; charset=utf-8\n\n"
    "This is a raw MIME message."
).encode("utf-8")

# Force multipart/form-data by passing `files`
with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.mimemessage.create(
        domain=domain,
        data={"to": "recipient@example.com"},
        files={"message": ("message.mime", mime_string)},
    )
    print(req.json())
```

### Domains

#### Get domains

```python
import os
from mailgun import Client

with Client(auth=("api", os.environ["APIKEY"])) as client:
    data = client.domainlist.get()
    print(data.json())
```

#### Get domains with filters

```python
import os
from mailgun import Client

with Client(auth=("api", os.environ["APIKEY"])) as client:
    data = client.domainlist.get(filters={"skip": 0, "limit": 10})
    print(data.json())
```

#### Get domains details

```python
import os
from mailgun import Client

domain_name = "python.test.com"

with Client(auth=("api", os.environ["APIKEY"])) as client:
    data = client.domains.get(domain=domain_name)
    print(data.json())
```

#### Create a domain

```python
import os
from mailgun import Client

data = {"name": "new.domain.com"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.domains.create(data=data)
```

#### Update a domain

```python
import os
from mailgun import Client


def update_simple_domain() -> None:
    """
    PUT /domains/<domain>
    :return:
    """
    domain_name = "python.test.domain5"
    data = {"name": domain_name, "spam_action": "disabled"}

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        request = client.domains.put(data=data, domain=domain_name)
        print(request.json())
```

#### Domain connections

```python
import os
from mailgun import Client


def get_connections() -> None:
    """
    GET /domains/<domain>/connection
    :return:
    """
    domain: str = os.environ["DOMAIN"]

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        request = client.domains_connection.get(domain=domain)
        print(request.json())
```

### Domain keys

#### List keys for all domains

List domain keys, and optionally filter by signing domain or selector. The page & limit data is only required when paging through the data.

```python
import os
from mailgun import Client


def get_dkim_keys() -> None:
    """
    GET /v1/dkim/keys
    :return:
    """
    query = {
        "page": "string",
        "limit": "0",
        "signing_domain": os.environ["DOMAIN"],
        "selector": "smtp",
    }

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        request = client.dkim_keys.get(filters=query)
        print(request.json())
```

#### Create a domain key

Create a domain key.
Note that once private keys are created or imported they are never exported.
Alternatively, you can import an existing PEM file containing an RSA private key in `PKCS #1`, `ASN.1 DER` format.
Note, the pem can be passed as a file attachment or as a form-string parameter.

```python
import os
import re
import subprocess
from pathlib import Path
from mailgun import Client


def post_dkim_keys() -> None:
    """
    POST /v1/dkim/keys
    :return:
    """
    secret_key_filename: str = os.environ["SECRET_KEY_FILENAME"]
    secret_key_path: Path = Path(secret_key_filename)
    ALLOWED_FILENAME_RE = re.compile(r"^[a-zA-Z0-9._-]{1,255}$")

    # Private key PEM file must be generated in PKCS1 format. You need 'openssl' on your machine
    # example:
    # openssl genrsa -traditional -out .server.key 2048
    if not ALLOWED_FILENAME_RE.match(secret_key_filename):
        raise ValueError(f"Invalid filename: {secret_key_filename!r}")
    subprocess.run(
        ["openssl", "genrsa", "-traditional", "-out", secret_key_filename, "--", "2048"],
        check=True,
        timeout=30,
    )

    files = [
        (
            "pem",
            ("server.key", secret_key_path.read_bytes()),
        )
    ]

    data = {
        "signing_domain": "python.test.domain5",
        "selector": "smtp",
        "bits": "2048",
    }

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        request = client.dkim_keys.create(data=data, files=files)
        print(request.json())
```

##### Update DKIM authority

```python
import os
from mailgun import Client


def put_dkim_authority() -> None:
    """
    PUT /domains/<domain>/dkim_authority
    :return:
    """
    domain: str = os.environ["DOMAIN"]
    data = {"self": "false"}

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        request = client.domains_dkimauthority.put(domain=domain, data=data)
        print(request.json())
```

#### Domain Tracking

##### Get tracking settings

```python
import os
from mailgun import Client


def get_tracking() -> None:
    """
    GET /domains/<domain>/tracking
    :return:
    """
    domain: str = os.environ["DOMAIN"]

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        request = client.domains_tracking.get(domain=domain)
        print(request.json())
```

### Webhooks

The SDK uses payload-based routing. You do not need to worry about calling `/v1`, `/v3`, or `/v4` APIs.
Simply use `client.domains_webhooks` and the SDK will automatically analyze your payload (e.g., looking for `event_types`) and upgrade the request to the modern `v4` multi-event API if applicable.

#### Create a webhook (v4 Multi-Event)

```python
import os
from mailgun import Client

data = {
    "event_types": "clicked,opened,delivered",  # Triggers v4 routing
    "url": "https://my-server.com/webhook",
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    client.domains_webhooks.create(domain=os.environ["DOMAIN"], data=data)
```

#### Get all webhooks

```python
import os
from mailgun import Client

with Client(auth=("api", os.environ["APIKEY"])) as client:
    client.domains_webhooks.get(domain=os.environ["DOMAIN"])
```

#### Create Account-Level Webhooks (v1)

```python
import os
from mailgun import Client

data = {"id": "clicked", "url": ["https://my-server.com/webhook"]}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.account_webhooks.create(data=data)
```

### Events

#### Retrieves a paginated list of events

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.events.get(domain=domain)
    print(req.json())
```

#### Get events by recipient

```python
import os
from mailgun import Client

params = {
    "begin": "Tue, 24 Nov 2025 09:00:00 -0000",
    "limit": 10,
    "recipient": "user@example.com",
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.events.get(filters=params)
```

### Bounce Classification

[API endpoint](https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/bounce-classification).

#### List statistic v2

Items that have no bounces and no delays (`classified_failures_count==0`) are not returned.

```python
import json
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

payload = {
    "start": "Wed, 12 Nov 2025 23:00:00 UTC",
    "end": "Thu, 13 Nov 2025 23:00:00 UTC",
    "resolution": "day",
    "duration": "24h0m0s",
    "dimensions": ["entity-name", "domain.name"],
    "metrics": [
        "critical_bounce_count",
        "non_critical_bounce_count",
        "critical_delay_count",
        "non_critical_delay_count",
        "delivered_smtp_count",
        "classified_failures_count",
        "critical_bounce_rate",
        "non_critical_bounce_rate",
        "critical_delay_rate",
        "non_critical_delay_rate",
    ],
    "filter": {
        "AND": [
            {
                "attribute": "domain.name",
                "comparator": "=",
                "values": [{"value": domain}],
            }
        ]
    },
    "include_subaccounts": True,
    "pagination": {"sort": "entity-name:asc", "limit": 10},
}

headers = {"Content-Type": "application/json"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.bounceclassification_metrics.create(data=json.dumps(payload), headers=headers)
    print(req.json())
```

### Tags New

Mailgun allows you to tag your email with unique identifiers. Tags are visible via our analytics tags
[API endpoint](https://documentation.mailgun.com/docs/inboxready/api-reference/optimize/mailgun/tags-new).

#### Get account tags

```python
import os
from mailgun import Client

data = {"pagination": {"sort": "lastseen:desc", "limit": 10}}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.analytics_tags.create(data=data)
```

#### Update account tag

Updates the tag description for an account.

```python
import os
from mailgun import Client

data = {
    "tag": "name-of-tag-to-update",
    "description": "updated tag description",
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.analytics_tags.update(data=data)
    print(req.json())
```

#### Post query to list account tags or search for single tag

Gets the list of all tags, or filtered by tag prefix, for an account.

```python
import os
from mailgun import Client

data = {
    "pagination": {"sort": "lastseen:desc", "limit": 10},
    "include_subaccounts": True,
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.analytics_tags.create(data=data)
    print(req.json())
```

#### Delete account tag

Deletes the tag for an account.

```python
import os
from mailgun import Client

data = {"tag": "name-of-tag-to-delete"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.analytics_tags.delete(data=data)
    print(req.json())
```

#### Get account tag limit information

Gets the tag limit and current number of unique tags for an account.

```python
import os
from mailgun import Client

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.analytics_tags_limits.get()
    print(req.json())
```

### Metrics & Logs

#### List Logs

Mailgun keeps track of every inbound and outbound message event and stores this log data. This data can be queried and
filtered to provide insights into the health of your email infrastructure
[API endpoint](https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/logs/post-v1-analytics-logs).

Gets customer event logs for an account.

```python
import json
import os
from mailgun import Client


def post_analytics_logs() -> None:
    """
    # Metrics
    # POST /analytics/logs
    :return:
    """
    domain: str = os.environ["DOMAIN"]

    nested_dict = {
        "start": "Wed, 24 Sep 2025 00:00:00 +0000",
        "end": "Thu, 25 Sep 2025 00:00:00 +0000",
        "filter": {
            "AND": [
                {
                    "attribute": "domain",
                    "comparator": "=",
                    "values": [{"label": domain, "value": domain}],
                }
            ]
        },
        "include_subaccounts": True,
        "pagination": {
            "sort": "timestamp:asc",
            "limit": 50,
        },
    }

    headers = {"Content-Type": "application/json"}

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        req = client.analytics_logs.create(data=json.dumps(nested_dict), headers=headers)
        print(req.json())
```

#### Get account metrics

Mailgun collects many different events and generates event metrics which are available in your Control Panel. This data
is also available via our analytics metrics
[API endpoint](https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/metrics).

Get filtered metrics for an account

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

data = {
    "start": "Sun, 08 Jun 2025 00:00:00 +0000",
    "end": "Tue, 08 Jul 2025 00:00:00 +0000",
    "resolution": "day",
    "duration": "1m",
    "dimensions": ["time"],
    "metrics": ["accepted_count", "delivered_count", "clicked_rate", "opened_rate"],
    "filter": {
        "AND": [
            {
                "attribute": "domain",
                "comparator": "=",
                "values": [{"label": domain, "value": domain}],
            }
        ]
    },
    "include_subaccounts": True,
    "include_aggregates": True,
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.analytics_metrics.create(data=data)
    print(req.json())
```

#### Get account usage metrics

```python
import os
from mailgun import Client


def post_analytics_usage_metrics() -> None:
    """
    # Usage Metrics
    # POST /analytics/usage/metrics
    :return:
    """
    data = {
        "start": "Sun, 08 Jun 2025 00:00:00 +0000",
        "end": "Tue, 08 Jul 2025 00:00:00 +0000",
        "resolution": "day",
        "duration": "1m",
        "dimensions": ["time"],
        "metrics": [
            "accessibility_count",
            "accessibility_failed_count",
            "domain_blocklist_monitoring_count",
            "email_preview_count",
            "email_preview_failed_count",
            "email_validation_bulk_count",
            "email_validation_count",
            "email_validation_list_count",
            "email_validation_mailgun_count",
            "email_validation_mailjet_count",
            "email_validation_public_count",
            "email_validation_single_count",
            "email_validation_valid_count",
            "image_validation_count",
            "image_validation_failed_count",
            "ip_blocklist_monitoring_count",
            "link_validation_count",
            "link_validation_failed_count",
            "processed_count",
            "seed_test_count",
        ],
        "include_subaccounts": True,
        "include_aggregates": True,
    }

    with Client(auth=("api", os.environ["APIKEY"])) as client:
        req = client.analytics_usage_metrics.create(data=data)
        print(req.json())
```

### Suppressions

#### Bounces

##### Create bounces

```python
import os
from mailgun import Client

data = {"address": "test120@gmail.com", "code": 550, "error": "Test error"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.bounces.create(data=data)
```

#### Unsubscribe

##### View all unsubscribes

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.unsubscribes.get(domain=domain)
    print(req.json())
```

##### Import list of unsubscribes

> [!IMPORTANT]
> It is strongly recommended that you open files in binary mode. Because the Content-Length header may be
> provided for you, and if it does this value will be set to the number of bytes in the file. Errors may occur if you
> open the file in text mode.

```python
import os
from pathlib import Path
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    files = {
        "unsubscribe2_csv": Path("mailgun/doc_tests/files/mailgun_unsubscribes.csv").read_bytes()
    }
    req = client.unsubscribes_import.create(domain=domain, files=files)
    print(req.json())
```

#### Complaints

##### Add complaints

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]
data = {"address": "bob@gmail.com", "tag": "compl_test_tag"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.complaints.create(data=data, domain=domain)
    print(req.json())
```

##### Import list of complaints

> [!IMPORTANT]
> It is strongly recommended that you open files in binary mode. Because the Content-Length header may be
> provided for you, and if it does this value will be set to the number of bytes in the file. Errors may occur if you
> open the file in text mode.

```python
import os
from pathlib import Path
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    files = {"complaints_csv": Path("mailgun/doc_tests/files/mailgun_complaints.csv").read_bytes()}
    req = client.complaints_import.create(domain=domain, files=files)
    print(req.json())
```

#### Whitelists

##### Delete all whitelists

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.whitelists.delete(domain=domain)
    print(req.json())
```

### Routes

#### Create a route

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]
data = {
    "priority": 0,
    "description": "Sample route",
    "expression": f"match_recipient('.*@{domain}')",
    "action": ["forward('http://myhost.com/messages/')", "stop()"],
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.routes.create(data=data)
    print(req.json())
```

#### Get a route by id

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.routes.get(domain=domain, route_id="xxxxxxxx")
    print(req.json())
```

### Mailing Lists

#### Create a mailing list

```python
import os
from mailgun import Client

data = {
    "address": "developers@my-domain.com",
    "description": "Mailgun developers list",
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.lists.create(data=data)
```

#### Get mailing lists members

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.lists_members_pages.get(domain=domain, address="developers@my-domain.com")
    print(req.json())
```

#### Delete mailing lists address

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.lists.delete(address=f"python_sdk2@{domain}")
    print(req.json())
```

### Templates

#### Get templates

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]
params = {"limit": 1}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.templates.get(domain=domain, filters=params)
    print(req.json())
```

#### Update a template

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]
data = {"description": "new template description"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.templates.put(data=data, domain=domain, template_name="template.name1")
    print(req.json())
```

#### Create a new template version

```python
import os
from mailgun import Client

data = {
    "tag": "v1",
    "template": "{{fname}} {{lname}}",
    "engine": "handlebars",
    "active": "yes",
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.templates.create(data=data, template_name="welcome.email", versions=True)
```

#### Get all template's versions

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.templates.get(domain=domain, template_name="template.name1", versions=True)
    print(req.json())
```

### IP Pools

#### Edit DIPP

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

data = {
    "name": "test_pool3",
    "description": "Test3",
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.ippools.patch(domain=domain, data=data, pool_id="1234567890")
    print(req.json())
```

#### Link an IP pool

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]
data = {"pool_id": "111222333444555666777"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.domains_ips.create(domain=domain, data=data)
    print(req.json())
```

### IPs

#### List account IPs

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.ips.get(domain=domain, filters={"dedicated": "true"})
    print(req.json())
```

#### Delete a domain's IP

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    request = client.domains_ips.delete(domain=domain, ip="100.111.222.222")
    print(request.json())
```

### Keys

The Keys API lets you view and manage api keys.

#### List Mailgun API keys

```python
import os
from mailgun import Client

query = {"domain_name": "python.test.domain5", "kind": "web"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.keys.get(filters=query)
    print(req.json())
```

#### Create Mailgun API key

```python
import os
from mailgun import Client


def post_keys() -> None:
    """
    POST /v1/keys

    This code generate a Web API key tied to the account user associated with the data inputted for the USER_EMAIL field and USER_ID  values.
    This is returned by the API in the "secret":"API_KEY" key/value pair. This key will authenticate the call (Get one's own user details) made to the /v5/users/me endpoint,   # pragma: allowlist secret
    and will return the user's data associated with the USER_EMAIL and USER_ID values.

    Important Notes:
    USER_EMAIL - The user login email address of the user that is trying to make the call to the /v5/users/me endpoint.
    SECONDS - How many seconds you want the key to be active before it expires.
    ROLE - The role of the API Key. This dictates what permissions the key has (https://help.mailgun.com/hc/en-us/articles/26016288026907-API-Key-Roles)
    USER_ID - The internal User ID of the user that is trying to call the /v5/users/me endpoint. This is present in the URL in the address bar when viewing the User details in the GUI or in Admin. Both will show /users/USER_ID in the address.
    DESCRIPTION - Description of the key.

    :return:
    """
    key: str = os.environ["APIKEY"]
    mailgun_email = os.environ["MAILGUN_EMAIL"]
    role = os.environ["ROLE"]
    user_id = os.environ["USER_ID"]
    user_name = os.environ["USER_NAME"]

    data = {
        "email": mailgun_email,
        "domain_name": "python.test.domain5",
        "kind": "web",
        "expiration": "3600",
        "role": role,
        "user_id": user_id,
        "user_name": user_name,
        "description": "a new key",
    }

    headers = {"Content-Type": "multipart/form-data"}

    with Client(auth=("api", key)) as client:
        req = client.keys.create(data=data, headers=headers)
        print(req.json())
```

### Credentials

#### List Mailgun SMTP credential metadata for a given domain

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    request = client.domains_credentials.get(domain=domain)
    print(request.json())
```

#### Create Mailgun SMTP credentials for a given domain

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]
data = {
    "login": f"alice_bob@{domain}",
    "password": "test_new_creds123",  # pragma: allowlist secret
}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    request = client.domains_credentials.create(domain=domain, data=data)
    print(request.json())
```

### Users

#### Get users on an account

```python
import os
from mailgun import Client

query = {"role": "admin", "limit": "0", "skip": "0"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.users.get(filters=query)
    print(req.json())
```

#### Get a user's details

```python
import os
from mailgun import Client

mailgun_email = os.environ["MAILGUN_EMAIL"]
role = os.environ["ROLE"]

query = {"role": role, "limit": "0", "skip": "0"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req1 = client.users.get(filters=query)
    users = req1.json()["users"]

    for user in users:
        if mailgun_email == user["email"]:
            req2 = client.users.get(user_id=user["id"])
            print(req2.json())
```

### Validations & Optimize APIs

Thanks to the dynamic routing engine, the SDK supports 265-path OpenAPI 3.1 parity across Mailgun's `v1`–`v5` APIs—including Email Validation (`v3`/`v4`), InboxReady & HBLs (`v1`/`v4`), `v4` Domains, `v1`/`v3` Dynamic Pools, `v2` Thresholds, `v1` Alerts/DKIM Management/DMARC, and `v3` Templates copy/rename (`copy=True`, `new_template_name="..."`):

```python
with Client(auth=("api", os.environ["APIKEY"])) as client:
    # InboxReady HBLs & IP Addresses (v1)
    hbls = client.monitoring_hbls.get()
    ip_addrs = client.inboxready_ip_addresses.get()

    # v4 Domains & v1/v3 Dynamic Pools
    domains_v4 = client.domains_v4.get()
    pools_v1 = client.dynamic_pools_v1_domains.get()

    # v2 Thresholds & Templates copy/rename (v3)
    limits = client.thresholds_v2_limits.get()
    client.templates.create(domain=os.environ["DOMAIN"], template_name="welcome", copy=True)
    client.templates.update(
        domain=os.environ["DOMAIN"],
        template_name="welcome",
        new_template_name="welcome-v2",
    )
```

#### Email validation

##### Create a single validation

```python
import os
from mailgun import Client

data = {"address": "test2@gmail.com"}
params = {"provider_lookup": "false"}

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.addressvalidate.create(data=data, filters=params)
    print(req.json())
```

##### Validate an email address

```python
import os
from mailgun import Client

# Note: Requires a paid Mailgun plan.
with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.addressvalidate.get(address="suspicious@example.com")
```

#### Inbox placement

##### Get all inbox

```python
import os
from mailgun import Client

domain: str = os.environ["DOMAIN"]

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.inbox_tests.get(domain=domain)
    print(req.json())
```

##### Fetch InboxReady placement tests

```python
import os
from mailgun import Client

with Client(auth=("api", os.environ["APIKEY"])) as client:
    req = client.inboxready_domains.get()
    print(req.json())
```

## Deprecation Warnings

The SDK includes an active Interceptor engine that protects your application from API drift.

If you attempt to call a legacy or deprecated Mailgun endpoint (such as the old `v3` address validation or `v1` bounce classification), the SDK will **not** break your code.
It will successfully execute the request but will emit a non-breaking Python `DeprecationWarning` and print a logger warning with instructions on which modern API endpoint to migrate to.

In `mailgun/routes.py`, `_DEPRECATED_ROUTES_PATTERNS` added explicit deprecation warnings for the legacy `/v1/spamtraps` family (`/v1/spamtraps`, `/v1/spamtraps/totals`, `/v1/spamtraps/filters`), directing users to the `v2` endpoint (`GET /v2/spamtraps`).

## Type Hinting

This SDK is fully type-hinted and complies with PEP 561 (`py.typed` included). Static type checkers (`mypy`, `pyright`) are enforced during CI checks.

Tracked `.pyi` stubs (`mailgun/client.pyi`, `mailgun/endpoints.pyi`) expose typed route properties for IDEs and static type checkers without requiring `[async]`. Unannotated routes resolved dynamically via `__getattr__` remain typed as `Any`.

## License

[Apache-2.0](https://choosealicense.com/licenses/apache-2.0/)

## Contribute

See [CONTRIBUTING.md](CONTRIBUTING.md) for details.

## Security

See [SECURITY.md](SECURITY.md) for vulnerability reporting and our security policies.

### Enterprise Security Audit Hooks (PEP 578)

For Enterprise and SecOps environments, the Mailgun SDK emits native Python audit events (`sys.audit`) for Zero-Trust monitoring, including:

- Outbound network requests (Egress tracking)
- CRLF Header Injection attempts
- Control Character Injection attempts (CWE-20)
- Server-Side Request Forgery (SSRF) bypass attempts (CWE-918)

You can globally **opt in** to have the SDK automatically listen to these events and pipe them to your standard `logging` infrastructure for SIEM integration:

```python
import logging
import os
from mailgun import Client
from mailgun.config import Config

logging.basicConfig(level=logging.INFO)

# Activate the PEP 578 Audit Listener globally during app startup
Config.enable_security_audit()

# Initialize the client safely
with Client(auth=("api", os.environ.get("APIKEY", "your-api-key"))) as client:
    # The audit hook will now automatically intercept and log events like:
    # "SECURITY AUDIT: Outbound API call tracked - GET https://api.mailgun.net/v3/domains"
    response = client.domains.get()
```

### Pre-Flight Delivery Validation (SpamGuard)

The SDK includes a zero-network static analyzer called **SpamGuard**. It evaluates your payload *before* making an HTTP request. If your HTML contains known spam triggers (like invalid tags) or if you attempt to send to malformed Internationalized Domain Names (IDN), the SDK fails fast locally.

```python
import os
from mailgun import Client
from mailgun.handlers.error_handler import DeliverabilityError

domain = os.environ["DOMAIN"]

with Client(auth=("api", "YOUR_API_KEY")) as client:
    try:
        client.messages.create(
            domain=domain,
            data={
                "from": "sender@YOUR_DOMAIN_NAME",
                "to": ["test@example.com"],
                "subject": "Hello",
                "html": "<html><script>alert('bad');</script></html>",  # Will trigger SpamGuard
            },
        )
    except DeliverabilityError as e:
        print(f"Pre-flight check failed! Risk score: {e.score}. Issues: {e.issues}")
```

### Verification & Quality Gates

The SDK is verified across **265 OpenAPI 3.1 paths (411 operations)** with 1:1 synchronous and asynchronous parity over ephemeral ECDSA P-384 loopback HTTPS, alongside `>=98%` per-file branch coverage, `mutmut` mutation testing, ClusterFuzzLite/Atheris fuzzing, and CodeQL hygiene gates.

## Contributors

- [@diskovod](https://github.com/diskovod)
- [@skupriienko](https://github.com/skupriienko)
- [@erz9engel](https://github.com/erz9engel)
