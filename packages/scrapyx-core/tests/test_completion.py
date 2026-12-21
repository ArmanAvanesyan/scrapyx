from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import pytest
from scrapy.crawler import Crawler
from scrapy.settings import Settings
from twisted.internet.defer import maybeDeferred

pytest.importorskip("faststream")
from scrapyx_core.extensions import completion_publisher as completion
from scrapyx_core.models.events import SpiderCompletionEvent


def extension(kind="rabbitmq", **settings):
    return completion.CompletionPublisherExtension(
        cast(
            Crawler,
            SimpleNamespace(settings=Settings({"BROKER_TYPE": kind, **settings}), signals=Mock()),
        )
    )


class Broker:
    def __init__(self, fail=None, close_fail=False):
        self.fail, self.close_fail = fail, close_fail
        self.calls = []

    async def start(self):
        self.calls.append("start")
        if self.fail == "start":
            raise RuntimeError("start failure")

    async def publish(self, event, **routing):
        self.calls.append((event, routing))
        if self.fail == "publish":
            raise RuntimeError("publish failure")

    async def close(self):
        self.calls.append("close")
        if self.close_fail:
            raise ValueError("close failure")


@pytest.mark.parametrize(
    "kind,routing",
    [("rabbitmq", {"queue": "spider.completion"}), ("redis", {"channel": "spider.completion"})],
)
def test_signal_publication_and_routing(monkeypatch, kind, routing):
    ext, broker = extension(kind), Broker()
    monkeypatch.setattr(ext, "_get_broker", lambda: broker)
    monkeypatch.setattr(completion, "deferToThread", maybeDeferred)
    results = []
    ext.spider_closed(SimpleNamespace(name="demo", items=[1], errors=[]), "finished").addCallback(
        results.append
    )
    assert results == [None]
    assert broker.calls[0] == "start" and broker.calls[-1] == "close"
    event, actual = broker.calls[1]
    assert actual == routing and event["items_count"] == 1 and event["status"] == "success"


@pytest.mark.parametrize(
    "fail,close_fail", [("start", False), ("publish", False), ("publish", True)]
)
def test_failures_are_observed_and_cleanup_preserves_original(
    monkeypatch, caplog, fail, close_fail
):
    ext, broker = extension(), Broker(fail, close_fail)
    monkeypatch.setattr(ext, "_get_broker", lambda: broker)
    monkeypatch.setattr(completion, "deferToThread", maybeDeferred)
    errors = []
    ext.spider_closed(SimpleNamespace(name="demo"), "cancelled").addErrback(
        lambda failure: errors.append(failure.value)
    )
    assert len(errors) == 1 and str(errors[0]) == f"{fail} failure"
    assert broker.calls[-1] == "close"
    assert "Completion event published" not in caplog.text


def test_configuration_signal_and_fresh_brokers(monkeypatch):
    with pytest.raises(ValueError):
        extension("invalid")
    with pytest.raises(ValueError):
        extension(RABBITMQ_URL="")
    crawler = SimpleNamespace(settings=Settings(), signals=Mock())
    completion.CompletionPublisherExtension.from_crawler(cast(Crawler, crawler))
    crawler.signals.connect.assert_called_once()
    monkeypatch.setattr(completion, "RabbitBroker", lambda _: Broker())
    monkeypatch.setattr(completion, "RedisBroker", lambda _: Broker())
    for kind in ("rabbitmq", "redis"):
        ext = extension(kind)
        assert ext._get_broker() is not ext._get_broker()
        assert "admin" not in ext.broker_url


def test_event_serialization():
    event = SpiderCompletionEvent(
        job_id="job",
        spider_name="demo",
        status="success",
        reason="finished",
        items_count=1,
        errors_count=0,
        project="test",
    )
    assert SpiderCompletionEvent.model_validate_json(event.model_dump_json()) == event


@pytest.mark.asyncio
async def test_new_faststream_stop_cleanup():
    from unittest.mock import AsyncMock

    broker = SimpleNamespace(stop=AsyncMock())
    await completion.CompletionPublisherExtension._close_broker(
        cast(completion.RabbitBroker, broker)
    )
    broker.stop.assert_awaited_once()
