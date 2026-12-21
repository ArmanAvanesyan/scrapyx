import pytest
from scrapy import signals
from scrapy.crawler import Crawler
from scrapy.settings import Settings
from scrapyx_core.base import BaseServiceSpider


class DemoSpider(BaseServiceSpider):
    name = "demo"


def test_crawler_config_and_item_signal(monkeypatch):
    monkeypatch.delenv("SCRAPYX_SERVICES_FILE", raising=False)
    crawler = Crawler(
        DemoSpider, Settings({"SERVICES": {"demo": {"CAPTCHA_REQUIRED": True, "SITE_KEY": "key"}}})
    )
    spider = DemoSpider.from_crawler(crawler, _job="job")
    assert spider.captcha_needed and spider.site_key == "key"
    assert spider.service_config["SITE_KEY"] == "key"
    crawler.signals.send_catch_log(
        signals.item_scraped, item={"x": 1}, response=None, spider=spider
    )
    assert spider.items == [{"x": 1}]
    spider.item_scraped({}, None, DemoSpider())
    assert len(spider.items) == 1
    other = DemoSpider()
    assert not other.items and other.cookiejar_key != spider.cookiejar_key
    assert other.service_config == {}
    spider.captcha_needed = False
    assert not spider.captcha_needed


@pytest.mark.asyncio
async def test_helpers(caplog):
    spider = DemoSpider(_job="job")
    assert await spider.validate_required_args(token="value")
    assert not await spider.validate_required_args(token="")
    assert await spider.yield_empty_item(dict) == {"job_id": ["job"]}
    spider.log_error("failed", "https://example.test")
    spider.log_error("other")
    results = spider.get_results()
    assert results["errors_count"] == 2 and results["items_count"] == 0
    assert results["errors"][0].endswith("https://example.test")
    assert "Missing required arguments: token" in caplog.text
