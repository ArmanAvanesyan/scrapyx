"""Provider transport with bounded retries and cancellation-aware deadlines."""

from __future__ import annotations

import json
from collections.abc import Generator
from io import BytesIO
from typing import Any, cast

from twisted.internet import defer, reactor
from twisted.web.client import Agent, FileBodyProducer, readBody
from twisted.web.http_headers import Headers


class CaptchaError(Exception):
    """Base captcha error."""

    permanent: bool = False


class PermanentCaptchaError(CaptchaError):
    permanent = True


class TransientCaptchaError(CaptchaError):
    permanent = False


class CaptchaProvider:
    """Captcha provider interface; transport retries exclude cancellation."""

    def __init__(self, api_key: str, agent: Agent, **kwargs: Any) -> None:
        self.api_key = api_key
        self.agent = agent
        self.request_timeout_s = float(kwargs.get("request_timeout_s", 15.0))
        self.http_retries = int(kwargs.get("http_retries", 2))
        if self.request_timeout_s <= 0 or self.http_retries < 0:
            raise ValueError(
                "Provider timeout must be positive and retries nonnegative"
            )
        self.clock = kwargs.get("clock", reactor)

    @defer.inlineCallbacks
    def _request_json(
        self, method: bytes, url: str, payload: dict | None = None
    ) -> Generator[defer.Deferred[Any], Any, dict]:
        for attempt in range(self.http_retries + 1):
            try:
                operation = self._read_json(method, url, payload)
                operation.addTimeout(self.request_timeout_s, self.clock)
                return (yield operation)
            except defer.CancelledError:
                raise
            except Exception as error:
                # URLs may contain the API key. Do not expose transport exception
                # strings, tracebacks or URLs in public errors or logs.
                if attempt == self.http_retries:
                    if isinstance(error, TransientCaptchaError):
                        raise
                    raise TransientCaptchaError("Provider transport failure") from None
                yield self._sleep(0.75 * (attempt + 1))
        raise AssertionError("Unreachable retry state")

    @defer.inlineCallbacks
    def _read_json(
        self, method: bytes, url: str, payload: dict | None
    ) -> Generator[defer.Deferred[Any], Any, dict]:
        kwargs: dict[str, Any] = {}
        if payload is not None:
            kwargs["headers"] = Headers({b"Content-Type": [b"application/json"]})
            # Twisted's zope interface stubs do not express the provided interface.
            kwargs["bodyProducer"] = cast(
                Any, FileBodyProducer(BytesIO(json.dumps(payload).encode()))
            )
        response = yield self.agent.request(method, url.encode(), **kwargs)
        if response.code != 200:
            raise TransientCaptchaError(f"Provider HTTP status {response.code}")
        body = yield readBody(response)
        try:
            data = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeError) as error:
            raise TransientCaptchaError("Invalid provider JSON") from error
        if not isinstance(data, dict):
            raise TransientCaptchaError("Provider JSON must be an object")
        return data

    def _get_json(self, url: str) -> defer.Deferred[dict]:
        """GET a JSON object within one deadline per attempt, including body."""
        return self._request_json(b"GET", url)

    def _post_json(self, url: str, payload: dict) -> defer.Deferred[dict]:
        """POST JSON within one deadline per attempt, including body."""
        return self._request_json(b"POST", url, payload)

    def _sleep(self, seconds: float) -> defer.Deferred[None]:
        pending: defer.Deferred[None] = defer.Deferred()
        delayed = self.clock.callLater(seconds, pending.callback, None)
        pending.addErrback(
            lambda failure: (
                (delayed.cancel(), failure)[1] if delayed.active() else failure
            )
        )
        return pending

    def submit(
        self, site_key: str, page_url: str, is_invisible: bool = False
    ) -> defer.Deferred[str]:
        """Submit captcha for solving. Returns captcha_id."""
        raise NotImplementedError

    def poll(self, captcha_id: str) -> defer.Deferred[str | None]:
        """Poll for solution. Returns solution or None if not ready."""
        raise NotImplementedError
