"""Webhook control flow and real SQLite consume-once behavior."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from scrapy import Request, signals
from scrapy.exceptions import IgnoreRequest, NotConfigured
from scrapy.settings import Settings
from scrapyx_mw.middlewares import captcha_webhook as module
from scrapyx_mw.providers import CaptchaError
from twisted.internet import defer
from twisted.internet.task import Clock


def capture(pending):
    result = []
    pending.addCallbacks(result.append, result.append)
    return result


@pytest.fixture
def webhook(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "Agent", lambda reactor: Mock())
    settings = Settings(
        {
            "CAPTCHA_ENABLED": True,
            "CAPTCHA_API_KEY": "test-key",
            "CAPTCHA_WEBHOOK_DB_PATH": str(tmp_path / "solutions.sqlite"),
            "CAPTCHA_2CAPTCHA_BASE": "https://provider.test",
            "CAPTCHA_2CAPTCHA_METHOD": "custom-recaptcha",
        }
    )
    return module.WebhookCaptchaMiddleware(settings)


@pytest.fixture
def spider():
    return SimpleNamespace(
        captcha_needed=True, site_key="site", logger=Mock(), service_config={}
    )


def test_database_consume_once_across_competing_consumers(webhook):
    with closing(sqlite3.connect(webhook.db_path)) as connection, connection:
        connection.execute(
            "INSERT INTO captcha_solutions(captcha_id,solution) VALUES (?,?)",
            ("id", "token"),
        )
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(webhook._get_solution, ["id", "id"]))
    assert results.count("token") == 1
    assert results.count(None) == 1
    assert webhook._get_solution("id") is None
    assert webhook._get_solution("id' OR 1=1 --") is None


def test_database_read_failure_is_not_reported_as_timeout(webhook):
    with closing(sqlite3.connect(webhook.db_path)) as connection, connection:
        connection.execute("DROP TABLE captcha_solutions")
    with pytest.raises(CaptchaError, match="database read failed"):
        webhook._get_solution("id")


def test_database_init_failure_disables_middleware(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "Agent", lambda reactor: Mock())
    settings = Settings(
        {
            "CAPTCHA_ENABLED": True,
            "CAPTCHA_API_KEY": "key",
            "CAPTCHA_WEBHOOK_DB_PATH": str(tmp_path / "missing" / "db"),
        }
    )
    with pytest.raises(NotConfigured, match="Cannot initialize"):
        module.WebhookCaptchaMiddleware(settings)


def test_disabled_webhook_is_not_configured():
    with pytest.raises(NotConfigured):
        module.WebhookCaptchaMiddleware(Settings())


def test_webhook_submit_uses_configured_endpoint_and_callback(webhook, spider):
    webhook.provider._get_json = Mock(
        return_value=defer.succeed({"status": 1, "request": "id"})
    )
    assert capture(webhook._submit("site-key", "https://page.test", spider)) == ["id"]
    url = webhook.provider._get_json.call_args.args[0]
    assert url.startswith("https://provider.test/in.php?")
    query = parse_qs(urlsplit(url).query)
    assert query["callbackUrl"] == [webhook.webhook_url]
    assert query["method"] == ["custom-recaptcha"]
    assert query["key"] == ["test-key"]


def test_webhook_submit_rejects_provider_error(webhook, spider):
    webhook.provider._get_json = Mock(
        return_value=defer.succeed({"status": 0, "request": "rejected"})
    )
    assert capture(webhook._submit("site", "https://page.test", spider))[0].check(
        CaptchaError
    )


def test_alternate_provider_submit_and_poll_fallback(webhook, spider):
    webhook.provider = Mock()
    webhook.provider.submit.return_value = defer.succeed("task")
    webhook.provider.poll.return_value = defer.succeed("token")
    spider.service_config = {"RECAPTCHA_INVISIBLE": True}
    assert capture(webhook._submit("site", "https://page.test", spider)) == ["task"]
    webhook.provider.submit.assert_called_once_with(
        "site", "https://page.test", is_invisible=True
    )
    assert capture(webhook._wait_solution("task", spider)) == ["token"]


def test_alternate_provider_failure_remains_typed(webhook, spider):
    webhook.provider = Mock()
    webhook.provider.submit.return_value = defer.fail(CaptchaError("unavailable"))
    assert capture(webhook._submit("site", "https://page.test", spider))[0].check(
        CaptchaError
    )


def test_wait_consumes_webhook_delivery(webhook, spider):
    with closing(sqlite3.connect(webhook.db_path)) as connection, connection:
        connection.execute(
            "INSERT INTO captcha_solutions(captcha_id,solution) VALUES (?,?)",
            ("id", "token"),
        )
    assert capture(webhook._wait_solution("id", spider)) == ["token"]
    assert webhook._get_solution("id") is None


def test_wait_timeout_uses_monotonic_clock(webhook, spider, monkeypatch):
    moments = iter([0, 0, 2])
    monkeypatch.setattr(module.time, "monotonic", lambda: next(moments))
    webhook._sleep = Mock(return_value=defer.succeed(None))
    assert capture(webhook._wait_solution("missing", spider, timeout_s=1)) == [None]
    webhook._sleep.assert_called_once_with(1)


@pytest.mark.parametrize("cached,needed", [(False, False), (True, True)])
def test_non_captcha_requests_are_unchanged(webhook, spider, cached, needed):
    spider.captcha_needed = needed
    request = Request(
        "https://page.test", meta={"recaptcha_solution": "token"} if cached else {}
    )
    assert capture(webhook.process_request(request, spider)) == [None]


def test_missing_site_key_is_rejected(webhook, spider):
    spider.site_key = None
    assert capture(webhook.process_request(Request("https://page.test"), spider))[
        0
    ].check(IgnoreRequest)


@pytest.mark.parametrize("solution", ["token", None])
def test_request_flow_accepts_solution_or_rejects_timeout(webhook, spider, solution):
    webhook._submit = Mock(return_value=defer.succeed("id"))
    webhook._wait_solution = Mock(return_value=defer.succeed(solution))
    request = Request("https://page.test")
    result = capture(webhook.process_request(request, spider))
    if solution:
        assert result == [None]
        assert request.meta["recaptcha_solution"] == "token"
        assert not spider.captcha_needed
    else:
        assert result[0].check(IgnoreRequest)
        assert "recaptcha_solution" not in request.meta


def test_crawler_signal_and_sleep(webhook, spider, monkeypatch):
    crawler = Mock()
    with monkeypatch.context() as patcher:
        patcher.setattr(
            module.WebhookCaptchaMiddleware, "__init__", lambda self, settings: None
        )
        instance = module.WebhookCaptchaMiddleware.from_crawler(crawler)
    crawler.signals.connect.assert_called_once_with(
        instance.spider_opened, signal=signals.spider_opened
    )
    webhook.spider_opened(spider)
    clock = Clock()
    monkeypatch.setattr(module, "reactor", clock)
    result = capture(webhook._sleep(0.5))
    assert result == []
    clock.advance(0.5)
    assert result == [None]
