"""Unit tests for the error-handling / secret-redaction helpers.

These stay pure (no DB, no network, no app import) so they run anywhere the
weight-math tests run. They lock in the guarantee that the Keitaro API key can
never surface in an error message.
"""

from __future__ import annotations

from app.services.keitaro_client import (
    REDACTED,
    KeitaroAPIError,
    redact,
)


def test_redact_replaces_secret_anywhere():
    secret = "super-secret-key"
    text = f"upstream said: {secret} is invalid"
    assert redact(text, secret) == f"upstream said: {REDACTED} is invalid"
    assert secret not in redact(text, secret)


def test_redact_replaces_every_occurrence():
    secret = "k"
    assert redact("k and k and k", secret) == f"{REDACTED} and {REDACTED} and {REDACTED}"


def test_redact_without_secret_is_identity():
    assert redact("nothing to hide", None) == "nothing to hide"
    assert redact("nothing to hide", "") == "nothing to hide"


def test_redact_leaves_clean_text_untouched():
    secret = "super-secret-key"
    assert redact("a plain upstream message", secret) == "a plain upstream message"


def test_keitaro_api_error_message_format():
    err = KeitaroAPIError(502, "bad gateway", resource="/streams")
    assert err.status_code == 502
    assert err.message == "bad gateway"
    # The rendered exception string carries the status + resource + message.
    assert "502" in str(err)
    assert "/streams" in str(err)
    assert "bad gateway" in str(err)


def test_keitaro_api_error_never_contains_key_after_redaction():
    secret = "super-secret-key"
    raw = f"echo: {secret}"
    err = KeitaroAPIError(401, redact(raw, secret))
    assert secret not in str(err)
    assert REDACTED in str(err)