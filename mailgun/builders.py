"""Fluent message builders for the Mailgun API to improve Developer Experience (DX)."""

from __future__ import annotations

import mimetypes
from contextlib import suppress
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Self, Union

from mailgun._json import dumps as json_dumps
from mailgun.handlers.error_handler import DeliverabilityError
from mailgun.security import IdempotencyGuard, SecurityGuard, SpamGuard, SpamReport


if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Generator


CHUNK_SIZE: int = 512 * 1024  # 512KB

# Defines the 3-tuple structure: (filename, payload, content_type)
FileContent = Union[bytes, "ChunkedStreamer", IO[bytes]]
FileTuple = tuple[str, FileContent, str]


class ChunkedStreamer:
    """Generator-based stream for safe attachment processing (CWE-400 Defense).

    Lazily reads files in chunks to prevent Out-Of-Memory (OOM) crashes
    when processing large attachments in memory-constrained environments
    (like Serverless functions).
    """

    __slots__ = ("_eof", "_file", "_file_path", "chunk_size")

    def __init__(
        self,
        file_path: str | Path,
        *,
        safe_base_dir: str | Path | None = None,
        chunk_size: int = CHUNK_SIZE,
    ) -> None:
        """Init chunked streamer.

        Args:
            file_path: Path to the target attachment file.
            safe_base_dir: Sandbox base directory for path validation.
            chunk_size: Positive integer size in bytes per chunk.

        Raises:
            ValueError: If chunk_size is not a strictly positive integer.
        """
        if chunk_size <= 0:
            raise ValueError("chunk_size must be a strictly positive integer.")

        safe_path = SecurityGuard.validate_attachment_path(file_path, safe_base_dir)

        self._file_path = str(safe_path)
        self.chunk_size = chunk_size
        self._file: IO[bytes] | None = None
        self._eof = False

    def read(self, size: int) -> bytes:
        """File-like read method required by requests/httpx multipart encoders.

        Args:
            size: The maximum number of bytes to read.

        Returns:
            A byte string containing the read data.
        """
        if self._eof:
            return b""
        if self._file is None:
            self._file = SecurityGuard.open_safe_file(self._file_path)

        chunk = self._file.read(size)

        # Auto-close the file descriptor as soon as EOF is reached.
        # This guarantees teardown even if the HTTP library forgets to call .close().
        if not chunk:
            self._eof = True
            self.close()
            return b""

        return chunk

    def seek(self, offset: int, whence: int = 0) -> int:
        """Change the stream position to the given byte offset.

        Args:
            offset: The position to seek to relative to whence.
            whence: Reference point (0 for start, 1 for current, 2 for end).

        Returns:
            The new absolute stream position in bytes.
        """
        self._eof = False
        if offset == 0 and whence == 0:
            self.close()
            return 0
        if self._file is None:
            self._file = SecurityGuard.open_safe_file(self._file_path)
        return self._file.seek(offset, whence)

    def tell(self) -> int:
        """Return the current stream position in bytes.

        Returns:
            The current file pointer position.
        """
        if self._file is None:
            return 0
        return self._file.tell()

    def __iter__(self) -> Generator[bytes, None, None]:
        """Stream the file natively in chunks.

        Yields:
            Sequential byte chunks of the file payload.
        """
        try:
            # Sync the iterator with the class-level _file descriptor
            if self._file is None:
                self._file = SecurityGuard.open_safe_file(self._file_path)

            while True:
                chunk = self._file.read(self.chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            # The finally block executes if the generator exhausts
            # naturally OR if a network error causes a GeneratorExit early.
            self.close()

    async def __aiter__(self) -> AsyncGenerator[bytes, None]:
        """Safely stream chunks in an async context without blocking the event loop.

        Yields:
            Sequential byte chunks of the file payload.
        """
        import asyncio  # ruff: ignore[import-outside-top-level]

        try:
            if self._file is None:
                # Offload the blocking open() call to a thread pool
                self._file = await asyncio.to_thread(SecurityGuard.open_safe_file, self._file_path)

            while True:
                # Offload the blocking read() call to a thread pool
                chunk = await asyncio.to_thread(self._file.read, self.chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            self.close()

    def close(self) -> None:
        """Explicitly close the underlying file descriptor to prevent leaks.

        This method is automatically called by requests/httpx after the
        multipart payload has been fully transmitted.
        """
        file_obj = getattr(self, "_file", None)
        if file_obj is not None:
            with suppress(Exception):
                file_obj.close()
            self._file = None

    def __del__(self) -> None:
        """Safety net to prevent FD leaks if the object is garbage collected before being explicitly closed."""
        with suppress(Exception):
            self.close()

    @property
    def name(self) -> str:
        """The file name to satisfy some HTTP library introspection checks.

        Returns:
            The base name of the file.
        """
        return Path(self._file_path).name


class MailgunMessageBuilder:  # ruff: ignore[too-many-public-methods]
    """Fluent builder for constructing Mailgun Send API payloads.

    Mitigates configuration errors by abstracting Mailgun's custom prefix
    syntax (h:, v:, o:) and handling attachment structures.
    """

    __slots__ = ("_domain", "_files", "_idempotency_safe", "_payload")

    def __init__(self, from_email: str) -> None:
        """Initialize the builder with a sender email."""
        SecurityGuard.validate_no_control_characters(from_email, "From Email")
        self._payload: dict[str, Any] = {"from": from_email, "to": []}
        self._files: list[tuple[str, FileTuple]] = []
        self._idempotency_safe: bool = True  # Enabled by default
        self._domain: str = from_email.rsplit("@", maxsplit=1)[-1] if "@" in from_email else ""

    def add_recipient(self, email: str, recipient_type: str = "to") -> Self:
        """Add a recipient (to, cc, bcc).

        Returns:
            The builder instance.

        Raises:
            ValueError: If an invalid recipient type is provided.
        """
        if recipient_type not in {"to", "cc", "bcc"}:
            msg = f"Invalid recipient type: {recipient_type}"
            raise ValueError(msg)
        SecurityGuard.validate_no_control_characters(email, "Recipient Email")

        if recipient_type not in self._payload:
            self._payload[recipient_type] = []

        # If it's a list, append. If it was converted to string, convert back to list
        if isinstance(self._payload[recipient_type], str):
            self._payload[recipient_type] = [self._payload[recipient_type]]

        self._payload[recipient_type].append(email)
        return self

    def set_subject(self, subject: str) -> Self:
        """Set the subject of the email.

        Returns:
            The builder instance.
        """
        SecurityGuard.validate_no_control_characters(subject, "Subject")
        self._payload["subject"] = subject
        return self

    def set_text(self, text: str) -> Self:
        """Set the plain text body of the email.

        Returns:
            The builder instance.
        """
        self._payload["text"] = text
        return self

    def set_html(self, html: str) -> Self:
        """Set the HTML body of the email.

        Returns:
            The builder instance.
        """
        self._payload["html"] = html
        return self

    def set_amp_html(self, amp_html: str) -> Self:
        """Set the AMP HTML content of the message.

        AMP part of the message. Please follow Google guidelines to compose and send AMP emails.

        Returns:
            The builder instance.
        """
        self._payload["amp-html"] = amp_html
        return self

    def set_template(self, template: str) -> Self:
        """Set the template name to be used for the message.

        Returns:
            The builder instance.
        """
        SecurityGuard.validate_no_control_characters(template, "Template")
        self._payload["template"] = template
        return self

    def add_custom_variable(self, key: str, value: Any) -> Self:
        """Add a custom v: variable to the email.

        Returns:
            The builder instance.
        """
        SecurityGuard.validate_no_control_characters(key, "Custom Variable Key")
        # Complex types must be serialized
        if isinstance(value, (dict, list)):
            safe_val = json_dumps(value)
        else:
            safe_val = str(value)
            SecurityGuard.validate_no_control_characters(safe_val, "Custom Variable Value")
        self._payload[f"v:{key}"] = safe_val
        return self

    def add_custom_header(self, key: str, value: str) -> Self:
        """Add a custom h: header to the email.

        Returns:
            The builder instance.
        """
        SecurityGuard.validate_no_control_characters(key, "Custom Header Key")
        SecurityGuard.validate_no_control_characters(value, "Custom Header Value")
        self._payload[f"h:{key}"] = value
        return self

    def add_option(self, key: str, *, value: bool | str) -> Self:
        """Adds an o:tracking or similar option.

        Returns:
            The builder instance.
        """
        SecurityGuard.validate_no_control_characters(key, "Option Key")
        safe_val = "yes" if value is True else "no" if value is False else value
        if isinstance(safe_val, str):
            SecurityGuard.validate_no_control_characters(safe_val, "Option Value")
        self._payload[f"o:{key}"] = safe_val
        return self

    @staticmethod
    def _prepare_attachment(
        file_path: str | Path,
        safe_base_dir: str | Path | None = None,
    ) -> tuple[Path, str]:
        """Validate attachment path/size and resolve MIME type.

        Returns:
            Tuple of validated file path and resolved MIME content type.
        """
        path = SecurityGuard.validate_attachment_path(file_path, safe_base_dir)
        SecurityGuard.check_file_size(path)
        content_type, _ = mimetypes.guess_type(str(path))
        return path, content_type or "application/octet-stream"

    def attach_file(self, file_path: str | Path, safe_base_dir: str | Path | None = None) -> Self:
        """Safely attach a file to the email, protected against Path Traversal and OOM.

        Standard attachment upload (Reads entire file into memory).
        Useful for small files (logos, receipts).

        Returns:
            The builder instance.
        """
        path, content_type = self._prepare_attachment(file_path, safe_base_dir)
        with SecurityGuard.open_safe_file(path) as safe_file:
            file_bytes = safe_file.read()
        self._files.append(("attachment", (path.name, file_bytes, content_type)))
        return self

    def attach_stream(
        self,
        file_path: str | Path,
        safe_base_dir: str | Path | None = None,
        chunk_size: int = CHUNK_SIZE,
    ) -> Self:
        """Memory-safe streamed attachment upload (CWE-400 protection).

        Uses ChunkedStreamer to lazily read the file. Highly recommended
        for large PDFs, videos, or datasets (up to 25MB).

        Args:
            file_path: Path to the target file.
            safe_base_dir: Guardrail directory to prevent Path Traversal (uses default zero-trust validation when ``None``).
            chunk_size: Bytes to read per iteration (default 512KB).

        Returns:
            The builder instance.
        """
        path, content_type = self._prepare_attachment(file_path, safe_base_dir)
        streamer = ChunkedStreamer(path, safe_base_dir=safe_base_dir, chunk_size=chunk_size)
        self._files.append(("attachment", (path.name, streamer, content_type)))
        return self

    def attach_inline(
        self,
        file_path: str | Path,
        cid: str | None = None,
        safe_base_dir: str | Path | None = None,
    ) -> Self:
        """Safely prepare and map an inline image attachment with an explicit Content-ID.

        This method instantly reads the file context into memory and terminates
        the file handler to prevent descriptor leaks in high-concurrency runtimes.

        Args:
            file_path: The local absolute or relative path to the target image/file.
            cid: Optional custom Content-ID alias. If omitted, the filename is used as the CID.
            safe_base_dir: Guardrail path directory to insulate against Path Traversal (CWE-22).

        Returns:
            The builder instance for fluent call chaining.
        """
        path, content_type = self._prepare_attachment(file_path, safe_base_dir)
        target_cid = cid or path.name
        with SecurityGuard.open_safe_file(path) as safe_file:
            file_bytes = safe_file.read()
        self._files.append(("inline", (target_cid, file_bytes, content_type)))
        return self

    def set_template_version(self, version: str) -> Self:
        """Set the template version to use.

        Returns:
            The builder instance.
        """
        self._payload["t:version"] = version
        return self

    def set_template_text(self, *, enable: bool) -> Self:
        """Enable or disable template text.

        Returns:
            The builder instance.
        """
        self._payload["t:text"] = "yes" if enable else "no"
        return self

    def set_template_variables(self, variables: dict[str, Any]) -> Self:
        """Set the variables for the template.

        Returns:
            The builder instance.
        """
        self._payload["t:variables"] = json_dumps(variables)
        return self

    def set_recipient_variables(self, variables: dict[str, dict[str, Any]]) -> Self:
        """Set recipient variables for batch sending.

        Maximum 1,000 recipients per batch.
        See Batch Sending https://documentation.mailgun.com/docs/mailgun/user-manual/sending-messages/batch-sending.

        Returns:
            The builder instance.
        """
        self._payload["recipient-variables"] = json_dumps(variables)
        return self

    def check_deliverability(self) -> dict[str, float | list[str] | bool] | SpamReport:
        """Performs a local, zero-network static analysis of the current HTML payload to detect common structural spam triggers.

        Returns:
            A dictionary containing a deliverability score and a list of identified issues.
        """
        html_payload = self._payload.get("html")
        if not html_payload:
            return {"score": 100.0, "issues": ["No HTML content to analyze."], "is_safe": True}

        return SpamGuard.check_html(html_payload)

    def assert_deliverable(self, min_score: float = 80.0) -> Self:
        """Enforce local SpamGuard deliverability threshold before sending.

        Args:
            min_score: Minimum acceptable deliverability score (default ``80.0``).

        Returns:
            The builder instance for fluent call chaining.

        Raises:
            DeliverabilityError: If the score is below ``min_score`` or critical issues exist.
        """
        report = self.check_deliverability()
        raw_score = report["score"]
        score = float(raw_score) if isinstance(raw_score, (int, float)) else 0.0
        raw_issues = report["issues"]
        issues = [str(item) for item in raw_issues] if isinstance(raw_issues, list) else []
        is_safe = bool(report["is_safe"])
        has_critical = any("CRITICAL" in issue for issue in issues)
        if score < min_score or not is_safe or has_critical:
            raise DeliverabilityError(score=score, issues=issues)
        return self

    def set_idempotency_safe(self, *, safe: bool = True) -> Self:
        """Enable or disable automatic idempotency key generation.

        Args:
            safe: Whether to automatically generate and attach an X-Idempotency-Key.

        Returns:
            The builder instance.
        """
        self._idempotency_safe = safe
        return self

    def build(self) -> tuple[dict[str, Any], list[tuple[str, FileTuple]] | None]:
        """Finalize the payload for the sync and async clients.

        Returns:
            A tuple containing the payload dictionary and the list of files to be attached.
        """
        final_payload = self._payload.copy()

        if self._idempotency_safe and "h:X-Idempotency-Key" not in final_payload:
            idempotency_key = IdempotencyGuard.generate_key(
                self._domain,
                final_payload,
                self._files,
            )
            final_payload["h:X-Idempotency-Key"] = idempotency_key

        for key in ["to", "cc", "bcc"]:
            if key in final_payload and isinstance(final_payload[key], list):
                #  Only collapse into a string if the list actually has items
                if final_payload[key]:
                    final_payload[key] = ",".join(final_payload[key])
                else:
                    del final_payload[key]

        files_copy = list(self._files) if self._files else None
        return final_payload, files_copy


class MailgunTemplateBuilder:
    """Fluent builder for constructing Mailgun Template creation/update payloads.

    Works identically for both Domain Templates (v3) and Account Templates (v4)
    as the underlying multipart/form-data payload schema is exactly the same.
    """

    __slots__ = ("_payload",)

    def __init__(self, name: str | None = None) -> None:
        """Initialize the builder.

        Args:
            name: Required for creating a new template, but optional for PUT/Updates.

        Raises:
            ValueError: If an invalid configuration is detected.
        """
        self._payload: dict[str, Any] = {}
        if name is not None:
            if not name:
                raise ValueError("Template name cannot be empty.")
            self._payload["name"] = name

    def set_description(self, description: str) -> Self:
        """Set an optional description for the template.

        Returns:
            The builder instance.
        """
        self._payload["description"] = description
        return self

    def set_template_content(self, content: str) -> Self:
        """Set the raw HTML/text content of the template.

        Returns:
            The builder instance.

        Raises:
            ValueError: If the content is empty.
        """
        if not content:
            raise ValueError("Template content cannot be empty.")
        self._payload["template"] = content
        return self

    def set_engine(self, engine: str = "handlebars") -> Self:
        """Set the template engine. Mailgun currently defaults to 'handlebars'.

        Returns:
            The builder instance.
        """
        self._payload["engine"] = engine
        return self

    def set_tag(self, tag: str) -> Self:
        """Set the specific version tag (e.g. 'v1', 'initial').

        Returns:
            The builder instance.
        """
        self._payload["tag"] = tag
        return self

    def set_version_comment(self, comment: str) -> Self:
        """Add a comment for the specific version being created or copied.

        Returns:
            The builder instance.
        """
        self._payload["comment"] = comment
        return self

    def set_active(self, *, active: bool) -> Self:
        """Define if this specific version should be set as active.

        Returns:
            The builder instance.
        """
        self._payload["active"] = "yes" if active else "no"
        return self

    def set_headers(self, headers: dict[str, str]) -> Self:
        """Set default email headers (From, Subject, Reply-To) for the template.

        These will be overridden if the same headers are provided during send.

        Returns:
            The builder instance.
        """
        self._payload["headers"] = json_dumps(headers)
        return self

    def set_copy_requests(self, requests_list: list[dict[str, str]]) -> Self:
        """Set the JSON payload for copying a template to multiple domains/accounts.

        Example: [{"account_id": "acc-1", "name": "new-name"}]
        Note: This is used for the /copy endpoint, which expects application/json.

        Returns:
            The builder instance.
        """
        self._payload["requests"] = requests_list
        return self

    def build(self) -> dict[str, Any]:
        """Finalize the payload for the sync and async clients.

        Returns:
            The template payload dictionary.

        Raises:
            ValueError: If the payload is empty.
        """
        if not self._payload:
            raise ValueError("Cannot build an empty template payload.")

        return self._payload.copy()
