"""Bounded webhook delivery whose Deferred participates in Scrapy shutdown."""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any

import httpx
from scrapy import signals
from scrapy.crawler import Crawler
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential
from twisted.internet.defer import Deferred
from twisted.internet.threads import deferToThread

logger = logging.getLogger(__name__)


class WebhookExtension:
    """Send configured completion callbacks without blocking the reactor.

    Scrapy waits for the returned Deferred. Exhausted requests remain failures;
    configured retries and HTTP timeouts are enforced by the worker thread.
    """

    def __init__(self, crawler: Crawler) -> None:
        self.crawler = crawler
        self.enabled = crawler.settings.getbool("WEBHOOK_ENABLED", False)
        self.global_webhook_url = crawler.settings.get("GLOBAL_WEBHOOK_URL")
        self.webhook_timeout = crawler.settings.getfloat("WEBHOOK_TIMEOUT", 30)
        self.webhook_retries = crawler.settings.getint("WEBHOOK_RETRIES", 3)
        self.webhook_urls = crawler.settings.getdict("WEBHOOK_URLS", default={})
        if not math.isfinite(self.webhook_timeout) or self.webhook_timeout <= 0:
            raise ValueError("WEBHOOK_TIMEOUT must be positive and finite")
        if self.webhook_retries < 1:
            raise ValueError("WEBHOOK_RETRIES must be a positive attempt count")

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> WebhookExtension:
        extension = cls(crawler)
        if extension.enabled:
            crawler.signals.connect(extension.spider_closed, signal=signals.spider_closed)
        return extension

    def spider_closed(self, spider: Any, reason: str) -> Deferred[None] | None:
        if not self.enabled:
            return None
        url = self._get_webhook_url(spider)
        if url is None:
            return None
        return deferToThread(self._send_webhook, url, self._build_event_data(spider, reason))

    def _get_webhook_url(self, spider: Any) -> str | None:
        value = self.webhook_urls.get(spider.name) or self.global_webhook_url
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Webhook URLs must be nonempty strings")
        return value

    def _build_event_data(self, spider: Any, reason: str) -> dict[str, Any]:
        return {
            "job_id": getattr(spider, "job_id", "unknown"),
            "spider_name": spider.name,
            "status": "success" if reason == "finished" else "failed",
            "reason": reason,
            "items_count": len(getattr(spider, "items", [])),
            "errors_count": len(getattr(spider, "errors", [])),
            "project": self.crawler.settings.get("BOT_NAME", "unknown"),
            "items": getattr(spider, "items", []),
            "errors": getattr(spider, "errors", []),
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }

    def _send_webhook(self, webhook_url: str, event_data: dict[str, Any]) -> None:
        retry = Retrying(
            stop=stop_after_attempt(self.webhook_retries),
            wait=wait_exponential(multiplier=1, min=2, max=60),
            retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.RequestError)),
            reraise=True,
        )
        with httpx.Client(timeout=self.webhook_timeout) as client:
            retry(lambda: client.post(webhook_url, json=event_data).raise_for_status())
        logger.info("Webhook delivered for spider %s", event_data["spider_name"])
