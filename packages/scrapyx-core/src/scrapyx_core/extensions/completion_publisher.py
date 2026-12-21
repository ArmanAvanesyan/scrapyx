"""Scrapy close-signal publication with observed completion and broker cleanup."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal, cast

from faststream.rabbit import RabbitBroker
from faststream.redis import RedisBroker
from scrapy import signals
from scrapy.crawler import Crawler
from twisted.internet.defer import Deferred
from twisted.internet.threads import deferToThread

from scrapyx_core.models.events import SpiderCompletionEvent

logger = logging.getLogger(__name__)


class CompletionPublisherExtension:
    def __init__(self, crawler: Crawler) -> None:
        self.crawler = crawler
        broker_type = crawler.settings.get("BROKER_TYPE", "rabbitmq")
        if broker_type not in {"rabbitmq", "redis"}:
            raise ValueError("BROKER_TYPE must be rabbitmq or redis")
        self.broker_type = cast(Literal["rabbitmq", "redis"], broker_type)
        self.broker_url = crawler.settings.get(
            "RABBITMQ_URL" if self.broker_type == "rabbitmq" else "REDIS_URL",
            "amqp://localhost:5672/"
            if self.broker_type == "rabbitmq"
            else "redis://localhost:6379/0",
        )
        if not isinstance(self.broker_url, str) or not self.broker_url.strip():
            raise ValueError("The configured broker URL must be a nonempty string")

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> CompletionPublisherExtension:
        extension = cls(crawler)
        crawler.signals.connect(extension.spider_closed, signal=signals.spider_closed)
        return extension

    def _get_broker(self) -> RabbitBroker | RedisBroker:
        # A new broker belongs to exactly one worker event loop. Never reuse a
        # closed asyncio client on a later spider's freshly-created loop.
        if self.broker_type == "rabbitmq":
            return RabbitBroker(self.broker_url)
        return RedisBroker(self.broker_url)

    def spider_closed(self, spider: Any, reason: str) -> Deferred[None]:
        event = SpiderCompletionEvent(
            job_id=getattr(spider, "job_id", None) or "",
            spider_name=spider.name,
            status="success" if reason == "finished" else "failed",
            reason=reason,
            items_count=len(getattr(spider, "items", [])),
            errors_count=len(getattr(spider, "errors", [])),
            project=self.crawler.settings.get("BOT_NAME", "unknown"),
        )
        return deferToThread(self._publish, event)

    def _publish(self, event: SpiderCompletionEvent) -> None:
        asyncio.run(self._publish_async(event))
        logger.info("Completion event published for spider %s", event.spider_name)

    async def _publish_async(self, event: SpiderCompletionEvent) -> None:
        broker = self._get_broker()
        try:
            await broker.start()
            if self.broker_type == "rabbitmq":
                await cast(RabbitBroker, broker).publish(
                    event.model_dump(), queue="spider.completion"
                )
            else:
                await cast(RedisBroker, broker).publish(
                    event.model_dump(), channel="spider.completion"
                )
        except BaseException:
            try:
                await self._close_broker(broker)
            except Exception:  # noqa: BLE001 -- preserve the original publication failure
                logger.warning("Broker cleanup failed after publication failure")
            raise
        else:
            await self._close_broker(broker)

    @staticmethod
    async def _close_broker(broker: RabbitBroker | RedisBroker) -> None:
        # FastStream 0.7 renamed close() to stop(); support both declared series.
        closer = getattr(broker, "stop", None) or getattr(cast(object, broker), "close", None)
        await cast(Callable[[], Awaitable[None]], closer)()
