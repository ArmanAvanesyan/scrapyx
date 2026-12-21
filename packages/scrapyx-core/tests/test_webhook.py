from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import pytest
from scrapy.crawler import Crawler
from scrapy.settings import Settings
from twisted.internet.defer import maybeDeferred

httpx = pytest.importorskip("httpx")
pytest.importorskip("tenacity")
from scrapyx_core.extensions import webhook


def extension(**settings):
    return webhook.WebhookExtension(
        cast(Crawler, SimpleNamespace(settings=Settings(settings), signals=Mock()))
    )


def test_disabled_and_missing_url():
    spider = SimpleNamespace(name="demo")
    assert extension().spider_closed(spider, "finished") is None
    assert extension(WEBHOOK_ENABLED=True).spider_closed(spider, "finished") is None


@pytest.mark.parametrize(
    "settings", [{"WEBHOOK_TIMEOUT": 0}, {"WEBHOOK_TIMEOUT": float("inf")}, {"WEBHOOK_RETRIES": 0}]
)
def test_invalid_settings(settings):
    with pytest.raises(ValueError):
        extension(**settings)


def test_signal_registration_and_url_selection():
    crawler = SimpleNamespace(settings=Settings({"WEBHOOK_ENABLED": True}), signals=Mock())
    webhook.WebhookExtension.from_crawler(cast(Crawler, crawler))
    crawler.signals.connect.assert_called_once()
    crawler.settings.set("WEBHOOK_ENABLED", False)
    crawler.signals.reset_mock()
    webhook.WebhookExtension.from_crawler(cast(Crawler, crawler))
    crawler.signals.connect.assert_not_called()
    ext = extension(
        GLOBAL_WEBHOOK_URL="https://global.test", WEBHOOK_URLS={"demo": "https://specific.test"}
    )
    assert ext._get_webhook_url(SimpleNamespace(name="demo")) == "https://specific.test"
    assert ext._get_webhook_url(SimpleNamespace(name="other")) == "https://global.test"
    with pytest.raises(ValueError):
        extension(GLOBAL_WEBHOOK_URL=123)._get_webhook_url(SimpleNamespace(name="demo"))


@pytest.mark.parametrize("succeed", [True, False])
def test_delivery_retries_and_observable_failure(monkeypatch, caplog, succeed):
    original_client = httpx.Client
    original_retry = webhook.Retrying
    attempts = []

    def handle(request):
        attempts.append(request)
        return httpx.Response(200 if succeed and len(attempts) == 2 else 503)

    monkeypatch.setattr(
        webhook.httpx,
        "Client",
        lambda **kwargs: original_client(transport=httpx.MockTransport(handle), **kwargs),
    )
    monkeypatch.setattr(
        webhook, "Retrying", lambda **kwargs: original_retry(sleep=lambda _: None, **kwargs)
    )
    monkeypatch.setattr(webhook, "deferToThread", maybeDeferred)
    ext = extension(
        WEBHOOK_ENABLED=True, GLOBAL_WEBHOOK_URL="https://example.test", WEBHOOK_RETRIES=2
    )
    results, errors = [], []
    deferred = ext.spider_closed(SimpleNamespace(name="demo", items=[{}], errors=["x"]), "finished")
    assert deferred is not None
    deferred.addCallbacks(results.append, lambda failure: errors.append(failure.value))
    assert len(attempts) == 2
    assert len(errors) == (0 if succeed else 1)
    assert bool(results) == succeed
    if not succeed:
        assert isinstance(errors[0], httpx.HTTPStatusError)
        assert "Webhook delivered" not in caplog.text
    data = ext._build_event_data(SimpleNamespace(name="demo"), "cancelled")
    assert data["status"] == "failed" and data["timestamp"].endswith("Z")
