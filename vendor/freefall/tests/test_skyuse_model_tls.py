"""SkyUse #2049 / #2068. Offline providers and the recording backend only."""

import asyncio
import ssl

import httpx
import pytest

from freefall.providers.base import ProviderError, blip_delay, next_step, tls_failure
from freefall.providers.fallback import is_retryable_error
from freefall.server.session import failure_note
from test_brain import _clicks
from test_model_blip_retry import run
from test_provider_fallback import CaptureTelemetry, make_brain
from test_unreadable_reply_retry import Planner


def bad_record():
    return ssl.SSLError(1, "[SSL: SSLV3_ALERT_BAD_RECORD_MAC] synthetic-private-name")


@pytest.mark.parametrize("error", [bad_record(), ssl.SSLEOFError(8, "EOF"), httpx.ReadError(
    "[SSL: UNEXPECTED_EOF_WHILE_READING] synthetic-private-name"
)])
def test_retry_before_delivery_only_once(error):
    assert tls_failure(error) == "stream"
    result, provider, backend, waits = run(error, "click 100 200\n", max_turns=1)
    assert waits == [1.0] and len(provider.calls) == 2
    assert _clicks(backend) == 1 and result.status != "error"


def test_late_stream_failure_after_a_dispatched_line_is_never_replayed():
    result, provider, backend, waits = run(["click 10 20\n", bad_record()], "click 10 20\n")
    assert result.status == "error" and waits == [] and len(provider.calls) == 1
    assert _clicks(backend) <= 1
    assert "synthetic-private-name" not in result.error


@pytest.mark.parametrize("certificate", [True, False])
@pytest.mark.parametrize("wrapped", [True, False])
def test_certificate_and_protocol_failures_never_retry_or_switch(certificate, wrapped):
    err = (
        ssl.SSLCertVerificationError(1, "synthetic-private-name")
        if certificate
        else ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] synthetic-private-name")
    )
    if wrapped:
        outer = httpx.ConnectError("unavailable")
        outer.__cause__ = err
        err = outer
    assert blip_delay(err) is None and not is_retryable_error(err)
    assert "try again" not in next_step(err).lower()
    main, other = Planner(err), Planner("click 10 20\n")
    events = CaptureTelemetry()
    brain, backend, _ = make_brain(main, [other], events=events)
    result = asyncio.run(brain.run("open"))
    assert result.status == "error" and len(main.calls) == 1 and not other.calls
    assert not backend.posted and "TLS" in result.error
    assert "synthetic-private-name" not in str(events.events) + result.error


def test_nested_verification_error_wins_even_over_retryable_or_parse_wrapper():
    outer = ProviderError("HTTP 503 XML syntax error", status=503, retryable=True)
    outer.__cause__ = httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]")
    outer.__cause__.__context__ = outer  # transport wrappers can have cycles
    assert tls_failure(outer) == "certificate"
    assert not is_retryable_error(outer) and blip_delay(outer) is None
    result, provider, backend, waits = run(outer, "click 10 20\n")
    assert len(provider.calls) == 1 and not waits and not backend.posted
    assert "certificate" in result.error


def test_a_wrapped_authentication_failure_never_uses_stream_retry():
    outer = ProviderError("HTTP 401", status=401)
    outer.__cause__ = bad_record()
    assert blip_delay(outer) is None and not is_retryable_error(outer)


def test_user_stop_during_retry_delay_releases_without_retrying():
    result, provider, backend, waits = run(bad_record(), "click 10 20\n", stop_during_wait=True)
    assert result.status == "stopped" and len(provider.calls) == 1
    assert not backend.posted and waits == [1.0]


def test_two_stream_drops_after_prior_receipt_warn_without_repeating_the_click():
    result, provider, backend, waits = run("click 10 20\n", bad_record(), bad_record(), "click 10 20\n")
    assert result.status == "error" and waits == [1.0] and len(provider.calls) == 3
    assert _clicks(backend) == 1
    assert "Check the app" in result.error and "after one retry" in result.error
    assert "try again" not in result.error and failure_note(result, result.error) == result.error


@pytest.mark.parametrize("dry", (False, True))
def test_connection_error_advice_depends_on_actual_receipt(dry):
    main = Planner("click 10 20\n", ssl.SSLCertVerificationError(1, "fixture"))
    brain, backend, _ = make_brain(main, dry_run=dry, early_done_threshold=None, app_response_timeout_s=0.01)
    result = asyncio.run(brain.run("open"))
    assert result.status == "error" and len(main.calls) == 2 and _clicks(backend) == 1
    assert "certificate" in result.error and ("Check the app" in result.error) is not dry
