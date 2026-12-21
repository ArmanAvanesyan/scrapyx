"""Deterministic polling ownership, deadline and failure contracts."""

from unittest.mock import Mock, patch

import pytest
import pytest_twisted
from scrapy import Request
from scrapy.settings import Settings
from scrapyx_mw.middlewares.captcha_polling import AsyncCaptchaMiddleware
from scrapyx_mw.providers import PermanentCaptchaError, TransientCaptchaError
from twisted.internet import defer, task


@pytest.fixture
def middleware():
    clock = task.Clock()
    with (
        patch("scrapyx_mw.middlewares.captcha_polling.Agent"),
        patch("scrapyx_mw.middlewares.captcha_polling.create_provider"),
    ):
        instance = AsyncCaptchaMiddleware(
            Settings({"CAPTCHA_ENABLED": True, "CAPTCHA_API_KEY": "fixture"}),
            clock=clock.seconds,
            scheduler=clock,
        )
    return instance


@pytest.fixture
def spider():
    return Mock(
        name="fixture",
        captcha_needed=True,
        site_key="key",
        reset_captcha_flag=False,
        service_config={},
    )


@pytest_twisted.inlineCallbacks
def test_many_waiters_receive_one_solution(middleware, spider):
    pending = defer.Deferred()
    middleware._solve = Mock(return_value=pending)
    requests = [Request("https://example.test/path") for _ in range(4)]
    work = [middleware.process_request(request, spider) for request in requests]
    pending.callback("token")
    yield defer.gatherResults(work)
    assert [request.meta["recaptcha_solution"] for request in requests] == ["token"] * 4
    assert middleware._solve.call_count == 1
    assert not middleware.inflight


@pytest_twisted.inlineCallbacks
def test_cancelled_waiter_does_not_cancel_owner_or_other_waiter(middleware, spider):
    pending = defer.Deferred()
    middleware._solve = Mock(return_value=pending)
    owner_request, cancelled_request, survivor_request = [
        Request("https://example.test") for _ in range(3)
    ]
    owner = middleware.process_request(owner_request, spider)
    cancelled = middleware.process_request(cancelled_request, spider)
    survivor = middleware.process_request(survivor_request, spider)
    cancelled.cancel()
    with pytest.raises(defer.CancelledError):
        yield cancelled
    assert not pending.called
    pending.callback("token")
    yield defer.gatherResults([owner, survivor])
    assert survivor_request.meta["recaptcha_solution"] == "token"
    assert "recaptcha_solution" not in cancelled_request.meta
    assert not middleware.inflight


@pytest_twisted.inlineCallbacks
def test_owner_failure_fails_all_waiters_and_allows_new_attempt(middleware, spider):
    pending = defer.Deferred()
    middleware._solve = Mock(return_value=pending)
    work = [
        middleware.process_request(Request("https://example.test"), spider)
        for _ in range(3)
    ]
    # Attach failure consumers before triggering the failure.
    results = []
    for item in work:
        item.addErrback(lambda error: results.append(error.value))
    pending.errback(TransientCaptchaError("provider unavailable"))
    yield defer.gatherResults(work)
    assert len(results) == 3
    assert all(isinstance(error, TransientCaptchaError) for error in results)
    assert not middleware.inflight
    assert not middleware.cache
    middleware._solve.return_value = defer.succeed("recovered")
    request = Request("https://example.test")
    yield middleware.process_request(request, spider)
    assert request.meta["recaptcha_solution"] == "recovered"


@pytest_twisted.inlineCallbacks
def test_owner_cancellation_releases_waiters_and_key(middleware, spider):
    pending = defer.Deferred()
    middleware._solve = Mock(return_value=pending)
    work = [
        middleware.process_request(Request("https://example.test"), spider)
        for _ in range(2)
    ]
    errors = []
    for item in work:
        item.addErrback(lambda error: errors.append(error.value))
    work[0].cancel()
    yield defer.gatherResults(work)
    assert len(errors) == 2
    assert all(isinstance(error, defer.CancelledError) for error in errors)
    assert not middleware.inflight


@pytest_twisted.inlineCallbacks
def test_expired_token_is_replaced_using_monotonic_clock(middleware, spider):
    request = Request("https://example.test")
    middleware._solve = Mock(side_effect=[defer.succeed("old"), defer.succeed("new")])
    yield middleware.process_request(request, spider)
    middleware._scheduler.advance(middleware.token_ttl_s)
    fresh = Request(request.url)
    yield middleware.process_request(fresh, spider)
    assert fresh.meta["recaptcha_solution"] == "new"
    assert middleware._solve.call_count == 2


@pytest_twisted.inlineCallbacks
def test_poll_retries_transient_failure_then_returns_token(middleware, spider):
    middleware.provider.submit.return_value = defer.succeed("id")
    middleware.provider.poll.side_effect = [
        defer.fail(TransientCaptchaError("retry")),
        defer.succeed("token"),
    ]
    with patch("scrapyx_mw.middlewares.captcha_polling.random.uniform", return_value=0):
        work = middleware._solve("key", "https://example.test", spider)
        middleware._scheduler.advance(10)
        assert (yield work) == "token"
    assert middleware.provider.poll.call_count == 2


@pytest_twisted.inlineCallbacks
def test_poll_timeout_and_cancellation_remove_scheduled_work(middleware, spider):
    middleware.provider.submit.return_value = defer.succeed("id")
    middleware.provider.poll.return_value = defer.succeed(None)
    middleware.poll_total = 1
    work = middleware._solve("key", "https://example.test", spider)
    middleware._scheduler.advance(10)
    with pytest.raises(TransientCaptchaError, match="timeout"):
        yield work
    work = middleware._solve("key", "https://example.test", spider)
    work.cancel()
    with pytest.raises(defer.CancelledError):
        yield work
    assert not middleware._scheduler.getDelayedCalls()


@pytest_twisted.inlineCallbacks
def test_permanent_failure_is_not_polled_again(middleware, spider):
    middleware.provider.submit.return_value = defer.succeed("id")
    middleware.provider.poll.return_value = defer.fail(
        PermanentCaptchaError("invalid key")
    )
    with pytest.raises(PermanentCaptchaError):
        yield middleware._solve("key", "https://example.test", spider)
    assert middleware.provider.poll.call_count == 1
    assert not middleware._scheduler.getDelayedCalls()


@pytest_twisted.inlineCallbacks
def test_missing_site_key_does_not_submit(middleware, spider):
    spider.site_key = None
    yield middleware.process_request(Request("https://example.test"), spider)
    middleware.provider.submit.assert_not_called()


@pytest_twisted.inlineCallbacks
def test_reentrant_request_observes_committed_token(middleware, spider):
    pending = defer.Deferred()
    middleware._solve = Mock(return_value=pending)
    owner = middleware.process_request(Request("https://example.test"), spider)
    waiter = middleware.process_request(Request("https://example.test"), spider)
    reentrant = Request("https://example.test/next")
    waiter.addCallback(lambda _: middleware.process_request(reentrant, spider))
    pending.callback("token")
    yield defer.gatherResults([owner, waiter])
    assert reentrant.meta["recaptcha_solution"] == "token"
    assert middleware._solve.call_count == 1


def test_crawler_factory_registers_startup_signal(middleware, spider):
    crawler = Mock(
        settings=Settings({"CAPTCHA_ENABLED": True, "CAPTCHA_API_KEY": "fixture"})
    )
    with (
        patch("scrapyx_mw.middlewares.captcha_polling.Agent"),
        patch("scrapyx_mw.middlewares.captcha_polling.create_provider"),
    ):
        instance = AsyncCaptchaMiddleware.from_crawler(crawler)
    crawler.signals.connect.assert_called_once()
    assert crawler.signals.connect.call_args.args[0] == instance.spider_opened
    instance.spider_opened(spider)
    spider.logger.info.assert_called_once()
