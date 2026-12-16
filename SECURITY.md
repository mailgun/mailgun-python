# Security Policy

## Supported Versions

| Version  | Supported          |
| -------- | ------------------ |
| 1.12.x   | :white_check_mark: |
| 1.11.x   | :white_check_mark: |
| < 1.11.0 | :x:                |

# Vulnerability Disclosure

If you think you have found a potential security vulnerability in mailgun, please open a
[draft Security Advisory](https://github.com/mailgun/mailgun-python/security/advisories/new) via GitHub. We will
coordinate verification and next steps through that secure medium.

If English is not your first language, please try to describe the problem and its impact to the best of your ability.
For greater detail, please use your native language, and we will try our best to translate it using online services.

Please also include the code you used to find the problem and the shortest amount of code necessary to reproduce it.

Please do not disclose this to anyone else. We will retrieve a CVE identifier if necessary and give you full credit
under whatever name or alias you provide. We will only request an identifier when we have a fix and can publish it in a
release.

We will respect your privacy and will only publicize your involvement if you grant us permission.

## Process

This following information discusses the process the project follows in response to vulnerability disclosures. If you
are disclosing a vulnerability, this section of the documentation lets you know how we will respond to your disclosure.

### Timeline

When you report an issue, one of the project members will respond to you within five days *at the outside*. In most
cases responses will be faster, usually within 48 hours. This initial response will at the very least confirm receipt of
the report.

If we were able to rapidly reproduce the issue, the initial response will also contain confirmation of the issue. If we
are not, we will often ask for more information about the reproduction scenario.

Our goal is to have a fix for any vulnerability released within two weeks of the initial disclosure. This may
potentially involve shipping an interim release that simply disables function while a more mature fix can be prepared,
but will in the vast majority of cases mean shipping a complete release as soon as possible.

Throughout the fix process we will keep you up to speed with how the fix is progressing. Once the fix is prepared, we
will notify you that we believe we have a fix. Often we will ask you to confirm the fix resolves the problem in your
environment, especially if we are not confident of our reproduction scenario.

At this point, we will prepare for the release. We will obtain a CVE number if one is required, providing you with full
credit for the discovery. We will also decide on a planned release date, and let you know when it is. This release date
will *always* be on a weekday.

At this point we will reach out to our major downstream packagers to notify them of an impending security-related patch
so they can make arrangements. In addition, these packagers will be provided with the intended patch ahead of time, to
ensure that they are able to promptly release their downstream packages.

On release day, we will push the patch to our public repository, along with an updated changelog that describes the
issue and credits you. We will then issue a PyPI release containing the patch.

At this point, we will publicise the release.

We will also explicitly mention which commits contain the fix to make it easier for other distributors and users to
easily patch their own versions of mailgun if upgrading is not an option.

## Transport Security & Post-Quantum Cryptography (NSA Dec 2026 Advisory)

In alignment with the [NSA December 2, 2026 Post-Quantum Cryptography advisory](https://words.filippo.io/nsa-advisory/), `mailgun-python` hardens outbound TLS connections in `mailgun.security` (`SecurityGuard.create_tls_context`, `SecureHTTPAdapter`, `Client`, and `AsyncClient`):

- **Minimum TLS 1.2 & Hardened Ciphers:** `TLSv1_2` minimum protocol version, `OP_NO_COMPRESSION`, and an AEAD-first TLS 1.2 cipher suite (`ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:!aNULL:!eNULL:!MD5:!3DES:!RC4:!SHA1:!kRSA`).
- **Key-Exchange Group Prioritization:** When supported by the underlying Python/OpenSSL build (`SSLContext.get_groups()` / `SSLContext.set_groups()`), `PREFERRED_TLS_GROUPS_DEFAULT` prioritizes post-quantum ML-KEM hybrids and 384-bit+ curves (`SecP384r1MLKEM1024`, `X25519MLKEM768`, `X448MLKEM1024`, `SecP256r1MLKEM768`, `secp384r1`, `secp521r1`, `X448`, `X25519`, `prime256v1`). Older OpenSSL builds gracefully no-op without calling single-curve `set_ecdh_curve`.
- **Strict PQC / P-384 Mode:** Set `MAILGUN_TLS_STRICT_PQC=1` or pass `allow_256bit_ecc=False` to `SecurityGuard.create_tls_context(allow_256bit_ecc=False)` to use `PREFERRED_TLS_GROUPS_STRICT`, omitting standalone 256-bit classical curves (`SecP256r1MLKEM768`, `X25519`, `prime256v1`).
- **Custom `ssl_context` & Verification Enforcement:** Both `Client(..., ssl_context=...)` and `AsyncClient(..., ssl_context=...)` accept a custom `ssl.SSLContext`. `SecurityGuard.resolve_tls_verify()` strictly rejects `verify=False` and `verify=None` (CWE-295), and `SecureHTTPAdapter.cert_verify()` isolates custom CA/client-cert contexts per connection without mutating shared cached contexts.
- **Webhook Verification Unaffected:** Mailgun webhook signature verification (`SecurityGuard.verify_webhook`, `mailgun.webhooks`) uses symmetric HMAC-SHA256, which retains 128-bit+ quantum resistance against Grover's algorithm and is unaffected by ECC/asymmetric key-exchange deprecation.

## Security Controls & Vulnerability Attestations (v1.12.0 Reference)

| Control / Advisory | Scope | Mechanism & Enforcement | Verification Artifact |
| --- | --- | --- | --- |
| `CERT VU#691395` (`orjson <= 3.13.0`) | Optional `[speedups]` JSON fast-path | `mailgun._json` enforces `MIN_SAFE_ORJSON_VERSION = (3, 13, 1)` and transparently falls back to stdlib `json` when `orjson <= 3.13.0` is installed or absent. | `security/mailgun.openvex.json` (`scripts/check_openvex.py`) |
| TLS 1.2+ AEAD & PQC Hardening (`CWE-295`) | Outbound `Client` & `AsyncClient` | `SecurityGuard.create_tls_context()` enforces `TLSv1_2`, `OP_NO_COMPRESSION`, AEAD-first ciphers, PQC hybrid groups, and rejects `verify=False` / `verify=None`. | `mailgun.security` |
| Path Traversal Hardening (`CWE-22`) | Domain & URL path segments | `SecurityGuard.sanitize_domain()` applies multi-pass `unquote()`, NFKC normalization, and strict `..` / slash / CRLF rejection. | `mailgun.security` |
| Webhook Replay & Signature (`CWE-294`) | `mailgun.webhooks` & `SecurityGuard` | Constant-time HMAC-SHA256 verification with 900s default timestamp TTL (`verify_webhook_signature`, `parse_webhook_event`, `parse_webhook_batch`). | `mailgun.webhooks` |
| Free-Threaded Concurrency (`3.14t`) | Caches & `MockMailgunClient` | Thread-safe locking around `_httpx2_cache`, `_endpoint_cache` singleton resolution, and mock request queues/recordings under Python `3.14t`. | `mailgun.client`, `mailgun.testing` |
