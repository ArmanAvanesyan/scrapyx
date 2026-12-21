from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import Any, cast

from scrapy import signals
from scrapy.exceptions import NotConfigured
from twisted.internet import defer, reactor
from twisted.web.client import Agent, HTTPConnectionPool

from ..providers import (
    CaptchaError,
    PermanentCaptchaError,
    TransientCaptchaError,
    create_provider,
)

HTTP_OK = 200


class AsyncCaptchaMiddleware:
    """
    Multi-provider captcha polling with:
    - Request timeouts
    - De-duplication per (spider, site_key, origin)
    - TTL cache of tokens
    - Exponential backoff with jitter
    - Support for 2captcha and CapSolver providers
    Compatible with your compliance_scraper settings & spider flags.
    """

    def __init__(
        self,
        settings: Any,
        *,
        clock: Callable[[], float] | None = None,
        scheduler: Any = None,
    ) -> None:
        if not settings.getbool("CAPTCHA_ENABLED", False):
            raise NotConfigured("CAPTCHA not enabled")

        self.api_key = settings.get("CAPTCHA_API_KEY")
        if not self.api_key:
            raise NotConfigured("CAPTCHA_API_KEY missing")

        self.token_ttl_s = int(settings.getint("CAPTCHA_TOKEN_TTL_SECONDS", 110))
        self.poll_initial = float(settings.getfloat("CAPTCHA_POLL_INITIAL_S", 4.0))
        self.poll_max = float(settings.getfloat("CAPTCHA_POLL_MAX_S", 45.0))
        self.poll_total = float(settings.getfloat("CAPTCHA_POLL_MAX_TIME_S", 180.0))
        self.http_timeout = float(settings.getfloat("CAPTCHA_HTTP_TIMEOUT_S", 15.0))
        self.http_retries = int(settings.getint("CAPTCHA_HTTP_RETRIES", 2))

        self._clock = clock or time.monotonic
        self._scheduler = scheduler if scheduler is not None else reactor
        self.cache: dict[str, tuple[str, float]] = {}
        self.inflight: dict[str, list[defer.Deferred[str]]] = {}
        pool = HTTPConnectionPool(reactor, persistent=True)
        self.agent = Agent(reactor, pool=pool)

        # Create provider based on settings
        provider_name = settings.get("CAPTCHA_PROVIDER", "2captcha")
        provider_settings = {
            "CAPTCHA_2CAPTCHA_BASE": settings.get(
                "CAPTCHA_2CAPTCHA_BASE", "https://2captcha.com"
            ),
            "CAPTCHA_2CAPTCHA_METHOD": settings.get(
                "CAPTCHA_2CAPTCHA_METHOD", "userrecaptcha"
            ),
            "CAPTCHA_CAPSOLVER_BASE": settings.get(
                "CAPTCHA_CAPSOLVER_BASE", "https://api.capsolver.com"
            ),
            "CAPTCHA_CAPSOLVER_TASK_TYPE": settings.get(
                "CAPTCHA_CAPSOLVER_TASK_TYPE", "ReCaptchaV2TaskProxyLess"
            ),
            "CAPTCHA_HTTP_TIMEOUT_S": self.http_timeout,
            "CAPTCHA_HTTP_RETRIES": self.http_retries,
        }
        self.provider = create_provider(
            provider_name, self.api_key, self.agent, provider_settings
        )

    @classmethod
    def from_crawler(cls, crawler: Any):
        m = cls(crawler.settings)
        crawler.signals.connect(m.spider_opened, signal=signals.spider_opened)
        return m

    def spider_opened(self, spider):
        spider.logger.info(
            f"AsyncCaptchaMiddleware (polling) active with provider: {self.provider.__class__.__name__}"
        )

    def _sleep(self, s: float):
        delayed = None

        def cancel(_: defer.Deferred[None]) -> None:
            if delayed is not None and delayed.active():
                delayed.cancel()

        d: defer.Deferred[None] = defer.Deferred(cancel)
        delayed = cast(Any, self._scheduler).callLater(s, d.callback, None)
        return d

    def _origin(self, url: str):
        from urllib.parse import urlparse

        p = urlparse(url)
        return f"{p.scheme}://{p.netloc}"

    def _key(self, spider, site_key, url):
        return f"{spider.name}:{site_key}:{self._origin(url)}"

    @defer.inlineCallbacks
    def process_request(self, request, spider):
        if not getattr(spider, "captcha_needed", False):
            return None
        site_key = getattr(spider, "site_key", None)
        if not site_key:
            return None

        k = self._key(spider, site_key, request.url)
        now = self._clock()
        hit = self.cache.get(k)
        if hit and hit[1] > now:
            request.meta["recaptcha_solution"] = hit[0]
            return None
        elif hit:
            self.cache.pop(k, None)

        if k in self.inflight:
            # A Deferred is a callback chain, not a broadcast channel. Each
            # request owns its waiter, so cancellation cannot cancel a peer.
            waiter: defer.Deferred[str] = defer.Deferred()
            self.inflight[k].append(waiter)
            sol = yield waiter
            request.meta["recaptcha_solution"] = sol
            return None

        self.inflight[k] = []
        try:
            sol = yield self._solve(site_key, request.url, spider)
        except Exception:
            from twisted.python.failure import Failure

            failure = Failure()
            for waiter in self.inflight.pop(k, []):
                if not waiter.called:
                    waiter.errback(failure)
            raise
        else:
            # Commit before notifying: a waiter callback may synchronously issue
            # another request, and must observe the completed token rather than
            # starting another paid provider operation.
            self.cache[k] = (sol, self._clock() + self.token_ttl_s)
            request.meta["recaptcha_solution"] = sol
            if getattr(spider, "reset_captcha_flag", True):
                spider.captcha_needed = False
            for waiter in self.inflight.pop(k, []):
                if not waiter.called:
                    waiter.callback(sol)
        return None

    @defer.inlineCallbacks
    def _solve(self, site_key, url, spider):
        try:
            # Check if this is invisible reCAPTCHA from service config
            is_invisible = False
            service_config = getattr(spider, "service_config", {})
            if service_config and service_config.get("RECAPTCHA_INVISIBLE"):
                is_invisible = True
                spider.logger.debug(f"Using invisible reCAPTCHA mode for {spider.name}")

            cid = yield self.provider.submit(site_key, url, is_invisible=is_invisible)
            start = self._clock()
            delay = self.poll_initial
            sol: str | None = None
            while True:
                if self._clock() - start > self.poll_total:
                    raise TransientCaptchaError("Captcha polling timeout")
                try:
                    sol = yield self.provider.poll(cid)
                except PermanentCaptchaError:
                    raise
                except TransientCaptchaError:
                    pass
                if sol:
                    return sol
                jitter = random.uniform(-0.5, 0.5)
                delay = min(self.poll_max, max(1.0, delay * 1.6 + jitter))
                yield self._sleep(delay)
        except CaptchaError as e:
            spider.logger.error(f"Captcha solving failed: {e}")
            raise
