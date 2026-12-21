"""Proxy selection and retry state contracts without network or real delays."""

import pytest
from scrapy import Request, Spider
from scrapy.exceptions import NotConfigured
from scrapy.http import Response
from scrapy.settings import Settings
from scrapyx_mw.middlewares import proxy_rotation, smart_retry
from twisted.internet.error import DNSLookupError
from twisted.internet.task import Clock


@pytest.fixture
def spider():
    return Spider(name="operational")


def test_proxy_sources_and_session_rotation(tmp_path, monkeypatch, spider):
    monkeypatch.setenv("TEST_PROXY_SOURCE", "https://env.test, ,socks5://env2.test")
    path = tmp_path / "proxies"
    path.write_text("http://file.test\n\n")
    mw = proxy_rotation.ProxyRotationMiddleware(
        Settings(
            {
                "SCRAPYX_PROXY_LIST": ["http://one.test", "invalid"],
                "SCRAPYX_PROXY_ENV_VAR": "TEST_PROXY_SOURCE",
                "SCRAPYX_PROXY_FILE": str(path),
                "SCRAPYX_PROXY_HEALTH_CHECK": False,
            }
        )
    )
    assert len(mw.proxy_list) == 4
    req = Request("https://target.test", meta={"session_id": "same"})
    mw.process_request(req, spider)
    second = Request("https://target.test/2", meta={"session_id": "same"})
    mw.process_request(second, spider)
    assert req.meta["proxy"] == second.meta["proxy"] == "http://one.test"
    third = Request("https://target.test/3")
    mw.process_request(third, spider)
    assert third.meta["proxy"] == "https://env.test"
    response = Response(req.url, status=200)
    assert mw.process_response(req, response, spider) is response
    mw.process_exception(req, DNSLookupError(), spider)
    assert mw.proxy_stats[req.meta["proxy"]]["requests"] == 2
    mw.process_response(req, Response(req.url, status=500), spider)
    mw.process_exception(req, DNSLookupError(), spider)
    assert req.meta["proxy"] in mw.failed_proxies
    assert (
        mw.process_exception(Request("https://other.test"), ValueError(), spider)
        is None
    )
    assert (
        mw.process_response(Request("https://other.test"), response, spider) is response
    )


@pytest.mark.parametrize("strategy", ["random", "weighted", "unknown"])
def test_proxy_selection_strategies_and_failure_reset(strategy, monkeypatch):
    monkeypatch.setenv("SCRAPYX_PROXY_LIST", "")
    mw = proxy_rotation.ProxyRotationMiddleware(
        Settings(
            {
                "SCRAPYX_PROXY_LIST": ["http://one.test", "http://two.test"],
                "SCRAPYX_PROXY_ROTATION_STRATEGY": strategy,
            }
        )
    )
    mw.failed_proxies.update(mw.proxy_list)
    assert mw._get_next_proxy(Request("https://target.test")) in mw.proxy_list
    assert not mw.failed_proxies
    mw.failed_proxies.update(mw.proxy_list)
    mw._perform_health_check()
    assert len(mw.failed_proxies) == 1
    assert mw.last_health_check > 0


def test_no_proxy_and_missing_file(monkeypatch, spider):
    monkeypatch.delenv("SCRAPYX_PROXY_LIST", raising=False)
    mw = proxy_rotation.ProxyRotationMiddleware(
        Settings({"SCRAPYX_PROXY_FILE": "/nonexistent/test/proxies"})
    )
    assert mw.process_request(Request("https://target.test"), spider) is None
    assert not mw._validate_proxy_format("http://[")
    assert not mw._validate_proxy_format("file://local")
    mw.health_check_enabled = False
    assert not mw._should_health_check()
    mw.health_check_enabled = True
    mw.last_health_check = 0
    assert mw._should_health_check()


def test_middleware_factories():
    from types import SimpleNamespace

    for cls, setting in [
        (proxy_rotation.ProxyRotationMiddleware, "SCRAPYX_PROXY_ROTATION_ENABLED"),
        (smart_retry.SmartRetryMiddleware, "SCRAPYX_SMART_RETRY_ENABLED"),
    ]:
        with pytest.raises(NotConfigured):
            cls.from_crawler(SimpleNamespace(settings=Settings()))
        assert isinstance(
            cls.from_crawler(SimpleNamespace(settings=Settings({setting: True}))), cls
        )


def test_retry_failures_circuit_and_success(monkeypatch, spider):
    monkeypatch.setattr(smart_retry.time, "time", lambda: 100)
    mw = smart_retry.SmartRetryMiddleware(
        Settings(
            {
                "SCRAPYX_RETRY_JITTER_ENABLED": False,
                "SCRAPYX_RETRY_CIRCUIT_BREAKER_THRESHOLD": 2,
            }
        )
    )
    req = Request("https://target.test")
    mw.clock = Clock()
    result = []
    deferred = mw.process_response(req, Response(req.url, status=503), spider)
    deferred.addCallback(result.append)
    assert not result
    mw.clock.advance(2)
    retry = result[0]
    assert retry.dont_filter
    assert retry.meta["retry_delay"] == 2
    assert mw.process_exception(req, DNSLookupError(), spider) is None
    assert mw._is_circuit_open("target.test")
    monkeypatch.setattr(smart_retry.time, "time", lambda: 200)
    assert not mw._is_circuit_open("target.test")
    success = Response(req.url, status=200)
    mw.process_response(req, success, spider)
    assert mw.circuit_breakers["target.test"]["failure_count"] == 0
    mw.spider_opened(spider)
    mw.spider_closed(spider)
    assert mw.retry_stats["target.test"]["successful_retries"] == 1


def test_retry_policy_exception_and_backoff_bounds(spider, monkeypatch):
    mw = smart_retry.SmartRetryMiddleware(
        Settings(
            {
                "SCRAPYX_RETRY_CIRCUIT_BREAKER_ENABLED": False,
                "SCRAPYX_RETRY_MAX_TIMES": 1,
                "SCRAPYX_RETRY_MAX_BACKOFF": 5,
            }
        )
    )
    req = Request("https://target.test", meta={"priority": 2})
    monkeypatch.setattr(smart_retry.random, "uniform", lambda *_: 0)
    assert mw._calculate_backoff_delay(req) == pytest.approx(1 / 1.5)
    mw.clock = Clock()
    result = []
    deferred = mw.process_exception(req, DNSLookupError(), spider)
    deferred.addCallback(result.append)
    mw.clock.advance(10)
    retry = result[0]
    assert retry.dont_filter
    assert (
        mw.process_response(retry, Response(req.url, status=503), spider).status == 503
    )
    assert mw.process_exception(req, DNSLookupError(), spider) is None
    assert not mw._should_retry(
        Request(req.url, meta={"dont_retry": True}), Response(req.url, status=503), None
    )
    assert not mw._should_retry(Request(req.url), None, ValueError())
    assert not mw._should_retry(Request(req.url), Response(req.url, status=200), None)
    assert mw._get_domain("http://[") == "unknown"
