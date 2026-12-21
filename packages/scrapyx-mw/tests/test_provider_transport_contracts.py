"""Actual provider transport lifecycle without external services or sleeping."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from scrapyx_mw.providers import base
from scrapyx_mw.providers.base import CaptchaProvider, TransientCaptchaError
from twisted.internet import defer
from twisted.internet.task import Clock


@pytest.fixture
def transport(monkeypatch):
    clock = Clock()
    agent = Mock()
    agent.request.side_effect = lambda *args, **kwargs: defer.succeed(
        SimpleNamespace(code=200)
    )
    monkeypatch.setattr(
        base, "readBody", lambda response: defer.succeed(b'{"token":"ok"}')
    )
    provider = CaptchaProvider(
        "secret-api-key", agent, clock=clock, request_timeout_s=2, http_retries=0
    )
    return provider, agent, clock


def capture(pending):
    result = []
    pending.addCallbacks(result.append, result.append)
    return result


def request(provider, method):
    # Keep runtime secrets out of the source lines shown by old Twisted tracebacks.
    url = "https://example.test/?key=secret-api-key"
    payload = {"clientKey": "secret-api-key"}
    if method == "GET":
        return provider._get_json(url)
    return provider._post_json(url, payload)


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_transport_success_and_request_shape(transport, method):
    provider, agent, clock = transport
    result = capture(request(provider, method))
    assert result == [{"token": "ok"}]
    assert agent.request.call_args.args[0] == method.encode()
    if method == "POST":
        assert agent.request.call_args.kwargs["headers"].getRawHeaders(
            b"Content-Type"
        ) == [b"application/json"]
    assert clock.getDelayedCalls() == []


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize(
    "body", [b"bad json", b"[]", b"null", b'"not an object"', b"\xff"]
)
def test_invalid_json_is_typed_failure(transport, monkeypatch, method, body):
    provider, agent, _clock = transport
    monkeypatch.setattr(base, "readBody", lambda response: defer.succeed(body))
    result = capture(request(provider, method))
    assert result[0].check(TransientCaptchaError)
    assert "secret-api-key" not in str(result[0].value)
    assert agent.request.call_count == 1


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_retry_then_success_uses_backoff_without_sleep(transport, method):
    provider, agent, clock = transport
    provider.http_retries = 2
    responses = [SimpleNamespace(code=503), SimpleNamespace(code=200)]
    agent.request.side_effect = lambda *args, **kwargs: defer.succeed(responses.pop(0))
    result = capture(request(provider, method))
    assert result == []
    clock.advance(0.74)
    assert agent.request.call_count == 1
    clock.advance(0.01)
    assert result == [{"token": "ok"}]
    assert agent.request.call_count == 2
    assert clock.getDelayedCalls() == []


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_http_failure_exhaustion_does_not_leak_url(transport, method, caplog):
    provider, agent, clock = transport
    provider.http_retries = 2
    agent.request.side_effect = lambda *args, **kwargs: defer.succeed(
        SimpleNamespace(code=503)
    )
    result = capture(request(provider, method))
    clock.advance(0.75)
    clock.advance(1.5)
    assert agent.request.call_count == 3
    assert result[0].check(TransientCaptchaError)
    assert "503" in str(result[0].value)
    assert "secret-api-key" not in str(result[0].value) + caplog.text


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_transport_exception_is_sanitized(transport, method, caplog):
    provider, agent, _clock = transport
    agent.request.side_effect = OSError("https://provider/?key=secret-api-key")
    result = capture(request(provider, method))
    assert result[0].check(TransientCaptchaError)
    assert "secret-api-key" not in result[0].getTraceback() + caplog.text


@pytest.mark.parametrize("stage", ["headers", "body"])
def test_timeout_includes_response_body(transport, monkeypatch, stage):
    provider, agent, clock = transport
    pending = defer.Deferred()
    if stage == "headers":
        agent.request.side_effect = lambda *args, **kwargs: pending
    else:
        monkeypatch.setattr(base, "readBody", lambda response: pending)
    result = capture(provider._get_json("https://example.test"))
    assert result == []
    clock.advance(2)
    assert result[0].check(TransientCaptchaError)
    assert clock.getDelayedCalls() == []


def test_cancellation_stops_retry_and_backoff(transport):
    provider, agent, clock = transport
    provider.http_retries = 3
    agent.request.side_effect = lambda *args, **kwargs: defer.succeed(
        SimpleNamespace(code=503)
    )
    pending = provider._get_json("https://example.test")
    result = capture(pending)
    pending.cancel()
    clock.advance(100)
    assert result[0].check(defer.CancelledError)
    assert agent.request.call_count == 1
    assert clock.getDelayedCalls() == []


@pytest.mark.parametrize("kwargs", [{"request_timeout_s": 0}, {"http_retries": -1}])
def test_invalid_transport_configuration(kwargs):
    with pytest.raises(ValueError):
        CaptchaProvider("key", Mock(), **kwargs)


def test_abstract_provider_contract(transport):
    provider, _, _ = transport
    with pytest.raises(NotImplementedError):
        provider.submit("key", "url")
    with pytest.raises(NotImplementedError):
        provider.poll("id")
