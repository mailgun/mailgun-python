"""Mailgun webhook signature verification and payload parsing helpers."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, NoReturn, NotRequired, TypedDict

from mailgun.handlers.error_handler import ApiError
from mailgun.security import SecurityGuard


__all__ = [
    "WebhookEvent",
    "WebhookPayload",
    "WebhookSignatureData",
    "WebhookVerificationError",
    "parse_webhook_batch",
    "parse_webhook_event",
    "verify_webhook_payload",
    "verify_webhook_signature",
]


class WebhookVerificationError(ApiError):
    """Raised when a Mailgun webhook payload or signature fails verification."""


class WebhookSignatureData(TypedDict):
    """Signature metadata block included in Mailgun webhook payloads."""

    timestamp: str | int
    token: str
    signature: str


WebhookPayload = TypedDict(
    "WebhookPayload",
    {
        "signature": WebhookSignatureData,
        "event-data": NotRequired[dict[str, Any]],
    },
)


MAX_WEBHOOK_PAYLOAD_BYTES: Final[int] = 5 * 1024 * 1024


def _mask_email(addr: str | None) -> str | None:
    if addr is None:
        return None
    local, sep, domain = addr.partition("@")
    if not sep or not local:
        return "***" if addr else addr
    return f"***@{domain}"


@dataclass(frozen=True, slots=True)
class WebhookEvent:
    """Typed, slotted representation of a verified Mailgun webhook event."""

    event: str
    recipient: str | None = None
    sender: str | None = None
    timestamp: float | int | str | None = None
    message_id: str | None = None
    event_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> WebhookEvent:
        """Construct a :class:`WebhookEvent` from a verified event mapping.

        Returns:
            WebhookEvent: Structured event instance with a shallow copy of *data*.
        """
        raw_copy = dict(data)
        envelope = raw_copy.get("envelope")
        message = raw_copy.get("message")
        headers = message.get("headers") if isinstance(message, Mapping) else None

        sender = raw_copy.get("sender")
        if not isinstance(sender, str) and isinstance(envelope, Mapping):
            env_sender = envelope.get("sender")
            sender = env_sender if isinstance(env_sender, str) else None
        if not isinstance(sender, str) and isinstance(headers, Mapping):
            hdr_from = headers.get("from")
            sender = hdr_from if isinstance(hdr_from, str) else None

        message_id = raw_copy.get("message-id") or raw_copy.get("Message-Id")
        if not isinstance(message_id, str) and isinstance(headers, Mapping):
            hdr_msg_id = headers.get("message-id")
            message_id = hdr_msg_id if isinstance(hdr_msg_id, str) else None

        recipient = raw_copy.get("recipient")
        event_name = raw_copy.get("event")
        event_id = raw_copy.get("id")
        ts = raw_copy.get("timestamp")

        return cls(
            event=str(event_name) if event_name is not None else "",
            recipient=recipient if isinstance(recipient, str) else None,
            sender=sender if isinstance(sender, str) else None,
            timestamp=ts if isinstance(ts, (int, float, str)) and not isinstance(ts, bool) else None,
            message_id=message_id if isinstance(message_id, str) else None,
            event_id=event_id if isinstance(event_id, str) else None,
            raw=raw_copy,
        )

    def __repr__(self) -> str:
        """Return a PII-redacted representation masking recipient and sender local-parts."""
        return (
            f"WebhookEvent(event={self.event!r}, "
            f"recipient={_mask_email(self.recipient)!r}, "
            f"sender={_mask_email(self.sender)!r}, "
            f"timestamp={self.timestamp!r}, "
            f"message_id={self.message_id!r})"
        )


def _reject_json_constant(value: str) -> NoReturn:
    msg = f"Invalid JSON constant in webhook payload: {value}"
    raise ValueError(msg)


def _decode_json_payload(
    payload: bytes | bytearray | memoryview | str,
) -> Any:
    if isinstance(payload, (bytes, bytearray, memoryview)):
        raw_bytes = bytes(payload)
        if len(raw_bytes) > MAX_WEBHOOK_PAYLOAD_BYTES:
            msg = "Webhook payload exceeds maximum allowed size."
            raise WebhookVerificationError(msg)
        try:
            raw_text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            msg = "Webhook payload is not valid UTF-8."
            raise WebhookVerificationError(msg) from exc
    else:
        if len(payload.encode("utf-8")) > MAX_WEBHOOK_PAYLOAD_BYTES:
            msg = "Webhook payload exceeds maximum allowed size."
            raise WebhookVerificationError(msg)
        raw_text = payload

    try:
        return json.loads(raw_text, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, TypeError, ValueError, RecursionError) as exc:
        msg = "Webhook payload is not valid JSON."
        raise WebhookVerificationError(msg) from exc


def _decode_payload_mapping(
    payload: Mapping[str, Any] | bytes | bytearray | memoryview | str,
) -> Mapping[str, Any]:
    if isinstance(payload, Mapping):
        return payload

    if not isinstance(payload, (bytes, bytearray, memoryview, str)):
        msg = (  # type: ignore[unreachable]
            f"Webhook payload must be a mapping, JSON string, or bytes, got {type(payload).__name__}."
        )
        raise WebhookVerificationError(msg)

    decoded = _decode_json_payload(payload)
    if not isinstance(decoded, Mapping):
        msg = "Webhook JSON payload must decode to a JSON object."
        raise WebhookVerificationError(msg)

    return decoded


def _extract_signature_parts(
    data: Mapping[str, Any],
) -> tuple[str, str | int, str, bool]:
    sig_obj = data.get("signature")
    is_envelope = isinstance(sig_obj, Mapping)
    source = sig_obj if is_envelope else data
    token = source.get("token")
    timestamp = source.get("timestamp")
    signature = source.get("signature")

    if (
        not isinstance(token, str)
        or not isinstance(signature, str)
        or isinstance(timestamp, bool)
        or not isinstance(timestamp, (str, int))
    ):
        msg = "Webhook payload is missing valid signature fields (token, timestamp, signature)."
        raise WebhookVerificationError(msg)

    return token, timestamp, signature, is_envelope


def verify_webhook_signature(
    signing_key: str | bytes,
    token: str,
    timestamp: str | int,
    signature: str,
    *,
    max_age_seconds: int = 900,
) -> bool:
    """Cryptographically verify a Mailgun webhook signature.

    Args:
        signing_key: Mailgun webhook signing key.
        token: Token string from the webhook signature block.
        timestamp: Timestamp string or integer from the webhook signature block.
        signature: Hex-encoded HMAC-SHA256 signature from the webhook payload.
        max_age_seconds: Maximum allowed age in seconds (default 900; ``<= 0`` disables TTL).

    Returns:
        bool: ``True`` if the signature is valid and within TTL, ``False`` otherwise.
    """
    return SecurityGuard.verify_webhook(
        signing_key=signing_key,
        token=token,
        timestamp=timestamp,
        signature=signature,
        max_age_seconds=max_age_seconds,
    )


def verify_webhook_payload(
    payload: Mapping[str, Any] | bytes | bytearray | memoryview | str,
    signing_key: str | bytes,
    *,
    max_age_seconds: int = 900,
) -> bool:
    """Verify a Mailgun webhook JSON envelope or flat form mapping.

    Args:
        payload: Parsed mapping or raw JSON ``str`` / ``bytes`` webhook payload.
        signing_key: Mailgun webhook signing key.
        max_age_seconds: Maximum allowed age in seconds (default 900; ``<= 0`` disables TTL).

    Returns:
        bool: ``True`` when the payload is well-formed and the signature is valid.
    """
    try:
        data = _decode_payload_mapping(payload)
        token, timestamp, signature, _ = _extract_signature_parts(data)
        return verify_webhook_signature(
            signing_key,
            token,
            timestamp,
            signature,
            max_age_seconds=max_age_seconds,
        )
    except (WebhookVerificationError, TypeError, ValueError):
        return False


def parse_webhook_event(
    payload: Mapping[str, Any] | bytes | bytearray | memoryview | str,
    signing_key: str | bytes,
    *,
    max_age_seconds: int = 900,
) -> dict[str, Any]:
    """Verify and extract a Mailgun webhook event dictionary.

    Args:
        payload: Parsed mapping or raw JSON ``str`` / ``bytes`` webhook payload.
        signing_key: Mailgun webhook signing key.
        max_age_seconds: Maximum allowed age in seconds (default 900; ``<= 0`` disables TTL).

    Returns:
        dict[str, Any]: Shallow copy of ``event-data`` for JSON envelopes, or the flat payload dict.

    Raises:
        WebhookVerificationError: If the payload is malformed, expired, or has an invalid signature.
    """
    data = _decode_payload_mapping(payload)
    token, timestamp, signature, is_envelope = _extract_signature_parts(data)

    try:
        is_valid = verify_webhook_signature(
            signing_key,
            token,
            timestamp,
            signature,
            max_age_seconds=max_age_seconds,
        )
    except (TypeError, ValueError) as exc:
        msg = "Invalid webhook signature parameters."
        raise WebhookVerificationError(msg) from exc

    if not is_valid:
        msg = "Webhook signature verification failed or timestamp expired."
        raise WebhookVerificationError(msg)

    if is_envelope:
        event_data = data.get("event-data")
        if not isinstance(event_data, Mapping):
            msg = "Webhook envelope is missing a valid 'event-data' mapping."
            raise WebhookVerificationError(msg)
        return dict(event_data)

    return dict(data)


def parse_webhook_batch(
    payload: (
        Mapping[str, Any]
        | list[Mapping[str, Any]]
        | bytes
        | bytearray
        | memoryview
        | str
    ),
    signing_key: str | bytes,
    *,
    max_age_seconds: int = 900,
) -> list[WebhookEvent]:
    """Verify and parse a single webhook event or a batch list of webhook events.

    Args:
        payload: Single event mapping, list of event mappings, or raw JSON ``str`` / ``bytes``.
        signing_key: Mailgun webhook signing key.
        max_age_seconds: Maximum allowed age in seconds (default 900; ``<= 0`` disables TTL).

    Returns:
        list[WebhookEvent]: Verified and structured webhook events.

    Raises:
        WebhookVerificationError: If the payload structure is invalid or any item fails verification.
    """
    items: list[Any]
    if isinstance(payload, Mapping):
        items = [payload]
    elif isinstance(payload, list):
        items = payload
    elif isinstance(payload, (bytes, bytearray, memoryview, str)):
        decoded = _decode_json_payload(payload)
        if isinstance(decoded, Mapping):
            items = [decoded]
        elif isinstance(decoded, list):
            items = decoded
        else:
            msg = "Webhook JSON batch payload must decode to an object or array."
            raise WebhookVerificationError(msg)
    else:
        msg = (  # type: ignore[unreachable]
            "Webhook batch payload must be a mapping, list, JSON string, or bytes, "
            f"got {type(payload).__name__}."
        )
        raise WebhookVerificationError(msg)

    events: list[WebhookEvent] = []
    for item in items:
        if not isinstance(item, Mapping):
            msg = "Each item in a webhook batch must be a mapping."
            raise WebhookVerificationError(msg)
        event_dict = parse_webhook_event(
            item,
            signing_key,
            max_age_seconds=max_age_seconds,
        )
        events.append(WebhookEvent.from_mapping(event_dict))
    return events
