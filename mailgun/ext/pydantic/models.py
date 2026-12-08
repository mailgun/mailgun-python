# mypy: disable-error-code="untyped-decorator"

import re
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator


# CWE-113: Strict detection of ASCII control characters (including CR/LF)
_CTRL_CHAR_REGEX = re.compile(r"[\x00-\x1f\x7f]")


def _is_valid_email_addr(addr: str) -> bool:
    """Validate an email address in strict O(n) linear time without regex backtracking.

    Returns:
        bool: True if the address has valid ``local@domain.tld`` syntax.
    """
    if not addr or _CTRL_CHAR_REGEX.search(addr) or any(ch.isspace() for ch in addr):
        return False
    local, sep, domain = addr.partition("@")
    if not sep or not local or not domain or "@" in domain:
        return False
    return (
        "." in domain
        and not domain.startswith(".")
        and not domain.endswith(".")
        and ".." not in domain
    )


def _validate_emails(value: str | list[str]) -> str | list[str]:
    """Internal validator for email formats.

    Args:
        value: The email or list of emails to validate.

    Returns:
        The validated email or list of emails.

    Raises:
        ValueError: If an email format is invalid or contains injection vectors.
    """
    if not value:
        raise ValueError("Email fields cannot be empty.")

    emails = [value] if isinstance(value, str) else value
    for email in emails:
        # 1. Poka-yoke: Prevent HTTP Header Injection / control characters (CWE-113)
        if _CTRL_CHAR_REGEX.search(email):
            msg = f"Security Alert (CWE-113): CRLF injection detected in email: '{email}'"
            raise ValueError(msg)

        # Quick format check. Ignore display names (e.g., "John Doe <a@b.com>")
        raw_email = email.split("<")[-1].replace(">", "").strip()
        if not _is_valid_email_addr(raw_email):
            msg = f"Invalid email format detected: '{email}'"
            raise ValueError(msg)
    return value


class SendMessageSchema(BaseModel):
    """Pydantic v2 Strict Schema for the Mailgun V3 Send Message endpoint.

    Provides compile-time safety, runtime validation, and auto-completion.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
        strict=True,
    )

    # Required fields
    to: str | list[str] = Field(..., description="Email address(es) of the recipient(s)")
    from_: str = Field(
        ...,
        validation_alias=AliasChoices("from", "from_"),
        serialization_alias="from",
        description="Email address of the sender",
    )

    # Optional recipients
    cc: str | list[str] | None = Field(default=None)
    bcc: str | list[str] | None = Field(default=None)

    # Subject and content (CWE-400: Strict memory bounding set to 25MB max)
    subject: str | None = Field(default=None, max_length=998)
    text: str | None = Field(default=None, max_length=25_000_000)
    html: str | None = Field(default=None, max_length=25_000_000)
    amp_html: str | None = Field(
        default=None,
        validation_alias=AliasChoices("amp-html", "amp_html"),
        serialization_alias="amp-html",
        max_length=25_000_000,
    )
    template: str | None = Field(default=None, max_length=255)

    # Container for dynamic Mailgun parameters
    custom_params: dict[str, str] = Field(default_factory=dict)

    @field_validator("subject", mode="after")
    @classmethod
    def validate_subject(cls, v: str | None) -> str | None:
        """Poka-yoke: Prevent CRLF Injection in email Subject (CWE-113 / RFC 5322).

        Args:
            v: The subject string to validate.

        Returns:
            The validated subject string or None.

        Raises:
            ValueError: If a CRLF injection sequence is detected in the subject.
        """
        if v is not None and _CTRL_CHAR_REGEX.search(v):
            msg = f"Security Alert (CWE-113): CRLF injection detected in subject: '{v}'"
            raise ValueError(msg)
        return v

    @field_validator("custom_params")
    @classmethod
    def validate_prefixes(cls, v: dict[str, str]) -> dict[str, str]:
        """Validates that custom parameter keys start with allowed Mailgun prefixes and contain no CRLFs.

        Args:
            v: Dictionary of custom parameters.

        Returns:
            The validated custom parameters dictionary.

        Raises:
            ValueError: If an unknown prefix or CRLF injection sequence is detected.
        """
        for key, val in v.items():
            if not key.startswith(("v:", "h:", "o:")):
                msg = (
                    f"Unknown custom parameter '{key}'. "
                    "Mailgun specific options must start with 'v:', 'h:', or 'o:'"
                )
                raise ValueError(msg)

            if len(key) <= 2:  # noqa: PLR2004
                msg_empty = (
                    f"Custom parameter '{key}' must include a non-empty key name after the prefix."
                )
                raise ValueError(msg_empty)

            match = _CTRL_CHAR_REGEX.search(key) or _CTRL_CHAR_REGEX.search(str(val))
            if match is not None:
                kind = (
                    "CRLF injection detected"
                    if match.group(0) in {"\r", "\n"}
                    else "Control characters detected"
                )
                msg_err = f"Security Alert (CWE-113): {kind} in custom parameter: '{key}'"
                raise ValueError(msg_err)

        return v

    @field_validator("to", "from_", "cc", "bcc", mode="after")
    @classmethod
    def check_email_formats(cls, v: Any) -> Any:
        """Validates the correct format of email addresses.

        Args:
            v: Raw email string or sequence of email strings.

        Returns:
            The validated email string or sequence.
        """
        if v is not None:
            _validate_emails(v)
        return v

    @model_validator(mode="after")
    def validate_body(self) -> "SendMessageSchema":
        """Cross-validation of body content.

        Returns:
            The validated instance of SendMessageSchema.

        Raises:
            ValueError: If no message body components (text, html, template, amp_html) are provided.
        """
        if not any([self.text, self.html, self.template, self.amp_html]):
            raise ValueError(
                "A Mailgun message must contain at least one body part: "
                "'text', 'html', 'amp_html', or 'template'.",
            )
        return self

    def to_mailgun_payload(self) -> dict[str, Any]:
        """SERIALIZER: Flattens custom_params into the top-level payload.

        Returns:
            Dictionary payload formatted for direct submission to the Mailgun API.
        """
        data: dict[str, Any] = self.model_dump(
            by_alias=True,
            exclude_none=True,
            exclude={"custom_params"},
        )
        data.update(self.custom_params)
        return data
