"""Tests for TLS group configuration when the OpenSSL build lacks get_groups/set_groups."""

from __future__ import annotations

from mailgun.security import PREFERRED_TLS_GROUPS_DEFAULT, _configure_tls_groups


class _ContextRaisesNotImplemented:
    """Context whose get_groups/set_groups raise NotImplementedError (old OpenSSL)."""

    def __init__(self, *, raise_on_set: bool) -> None:
        self._raise_on_set = raise_on_set
        self.set_calls: list[str] = []

    def get_groups(self) -> list[str]:
        raise NotImplementedError("Getting implemented groups requires OpenSSL 3.5 or later.")

    def set_groups(self, groups: str) -> None:
        if self._raise_on_set:
            raise NotImplementedError("Setting groups requires OpenSSL 3.5 or later.")
        self.set_calls.append(groups)


def test_not_implemented_get_groups_falls_back_to_candidates() -> None:
    ctx = _ContextRaisesNotImplemented(raise_on_set=False)
    assert _configure_tls_groups(ctx) == PREFERRED_TLS_GROUPS_DEFAULT  # type: ignore[arg-type]
    assert ctx.set_calls == [":".join(PREFERRED_TLS_GROUPS_DEFAULT)]


def test_not_implemented_get_and_set_groups_noop() -> None:
    ctx = _ContextRaisesNotImplemented(raise_on_set=True)
    assert _configure_tls_groups(ctx) == ()  # type: ignore[arg-type]
