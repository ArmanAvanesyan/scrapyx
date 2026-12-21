"""Operational extension contracts using real crawler settings and stats."""

import logging
from datetime import datetime, timedelta

import pytest
from scrapy import Spider
from scrapy.crawler import Crawler
from scrapy.exceptions import CloseSpider, NotConfigured
from scrapy.settings import Settings
from scrapy.statscollectors import MemoryStatsCollector
from scrapyx_mw.extensions import guardrails, log_redactor, telemetry
from scrapyx_mw.extensions.config_validator import ConfigValidator


class OperationalSpider(Spider):
    name = "operational"


def crawler(**settings):
    result = Crawler(OperationalSpider, Settings(settings))
    result.stats = MemoryStatsCollector(result)
    return result


@pytest.mark.parametrize(
    "cls",
    [
        guardrails.GuardrailsExtension,
        log_redactor.LogRedactorExtension,
        telemetry.TelemetryExtension,
    ],
)
def test_extensions_are_explicitly_opt_in(cls):
    with pytest.raises(NotConfigured):
        cls.from_crawler(crawler())


def test_validator_configuration_errors_and_signal_connection():
    with pytest.raises(ValueError, match="API_KEY"):
        ConfigValidator.from_crawler(crawler(CAPTCHA_ENABLED=True))
    with pytest.raises(ValueError, match="SITE_KEY"):
        ConfigValidator.from_crawler(
            crawler(SERVICES={"demo": {"CAPTCHA_REQUIRED": True}})
        )
    ConfigValidator.from_crawler(
        crawler(
            CAPTCHA_ENABLED=True,
            CAPTCHA_API_KEY="key",
            SERVICES={"demo": {"CAPTCHA_REQUIRED": True, "SITE_KEY": "site"}},
        )
    ).engine_started()


def test_redaction_in_message_and_positional_arguments(monkeypatch):
    handler = logging.NullHandler()
    monkeypatch.setattr(logging.root, "handlers", [handler])
    ext = log_redactor.LogRedactorExtension.from_crawler(
        crawler(SCRAPYX_LOG_REDACTION_ENABLED=True, SCRAPYX_REDACTION_PATTERNS=["["])
    )
    ext.spider_opened(OperationalSpider())
    assert len(handler.filters) == 1
    ext._install_filter()
    assert len(handler.filters) == 1
    record = logging.LogRecord(
        "test",
        logging.INFO,
        "",
        1,
        "password=long-secret %s %s",
        ("token=" + "a" * 24, 1),
        None,
    )
    assert handler.filters[0].filter(record)
    rendered = record.getMessage()
    assert "long-secret" not in rendered and "a" * 24 not in rendered
    assert "b" * 24 not in ext.redact("api_key=" + "b" * 24)


def test_telemetry_completed_and_failed_attempts(monkeypatch):
    clock = iter([10.0, 12.5, 15.0])
    monkeypatch.setattr(telemetry.time, "time", lambda: next(clock))
    cr = crawler(SCRAPYX_TELEMETRY_ENABLED=True)
    ext = telemetry.TelemetryExtension.from_crawler(cr)
    ext.spider_opened(OperationalSpider())
    ext.spider_closed(OperationalSpider(), "empty")
    ext.record_solve_start("ok")
    ext.record_solve_success("ok")
    ext.record_solve_start("fail")
    ext.record_solve_failure("fail", "timeout")
    ext.spider_closed(OperationalSpider(), "finished")
    assert cr.stats.get_value("captcha/attempts") == 2
    assert cr.stats.get_value("captcha/success_rate_pct") == 50
    assert cr.stats.get_value("captcha/last_solve_time_sec") == 2.5
    assert cr.stats.get_value("captcha/failures/timeout") == 1
    assert not ext.solve_start_times


class Clock(datetime):
    instant = datetime(2026, 1, 1, 12)

    @classmethod
    def now(cls, tz=None):
        return cls.instant


def test_guardrail_windows_budget_and_circuit(monkeypatch):
    monkeypatch.setattr(guardrails, "datetime", Clock)
    cr = crawler(
        SCRAPYX_GUARDRAILS_ENABLED=True,
        SCRAPYX_RATE_LIMIT_PER_HOUR=2,
        SCRAPYX_RATE_LIMIT_PER_DAY=3,
        SCRAPYX_MAX_SPEND_PER_DAY=0.004,
        SCRAPYX_CIRCUIT_BREAKER_THRESHOLD=2,
    )
    ext = guardrails.GuardrailsExtension.from_crawler(cr)
    ext.spider_opened(OperationalSpider())
    assert ext.check_rate_limit("demo") and ext.check_rate_limit("demo")
    assert not ext.check_rate_limit("demo")
    Clock.instant += timedelta(hours=2)
    assert ext.check_rate_limit("demo")
    assert not ext.check_rate_limit("demo")
    Clock.instant += timedelta(days=2)
    assert ext.check_rate_limit("demo")
    ext.record_solve_cost()
    assert cr.stats.get_value("captcha/remaining_budget") == 0.002
    with pytest.raises(CloseSpider):
        ext.record_solve_cost()
    ext.record_failure()
    ext.reset_circuit_breaker()
    assert ext.circuit_breaker_failures == 0
    ext.record_failure()
    with pytest.raises(CloseSpider):
        ext.record_failure()


def test_mapping_log_arguments_and_custom_pattern(monkeypatch):
    handler = logging.NullHandler()
    monkeypatch.setattr(logging.root, "handlers", [handler])
    ext = log_redactor.LogRedactorExtension.from_crawler(
        crawler(
            SCRAPYX_LOG_REDACTION_ENABLED=True,
            SCRAPYX_REDACTION_PATTERNS=["private-value"],
        )
    )
    record = logging.LogRecord(
        "test", logging.INFO, "", 1, "%(value)s", ({"value": "private-value"},), None
    )
    assert handler.filters[0].filter(record)
    assert record.getMessage() == "[REDACTED]"
    assert ext.redact("private-value") == "[REDACTED]"


def test_validator_rejects_null_key_and_blank_site():
    with pytest.raises(ValueError, match="API_KEY"):
        ConfigValidator.from_crawler(
            crawler(CAPTCHA_ENABLED=True, CAPTCHA_API_KEY=None)
        )
    with pytest.raises(ValueError, match="SITE_KEY"):
        ConfigValidator.from_crawler(
            crawler(SERVICES={"demo": {"CAPTCHA_REQUIRED": True, "SITE_KEY": "  "}})
        )
    with pytest.raises(ValueError, match="mappings"):
        ConfigValidator.from_crawler(crawler(SERVICES={"demo": 3}))


def test_guardrail_shutdown_signal_and_daily_budget_rollover(monkeypatch, caplog):
    from scrapy import signals

    monkeypatch.setattr(guardrails, "datetime", Clock)
    Clock.instant = datetime(2026, 1, 1, 12)
    cr = crawler(
        SCRAPYX_GUARDRAILS_ENABLED=True,
        SCRAPYX_RATE_LIMIT_PER_HOUR=1,
        SCRAPYX_RATE_LIMIT_PER_DAY=1,
        SCRAPYX_MAX_SPEND_PER_DAY=1,
    )
    ext = guardrails.GuardrailsExtension.from_crawler(cr)
    assert ext.check_rate_limit("demo")
    results = cr.signals.send_catch_log(signals.engine_stopped)
    assert all(value is None for _, value in results)
    assert "1 requests in last hour" in caplog.text
    ext.record_solve_cost()
    Clock.instant += timedelta(days=1)
    ext.record_solve_cost()
    assert ext.total_spend == ext.captcha_cost_per_solve
