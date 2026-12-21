"""Composition tests use real Scrapy settings and preserve application choices."""

from unittest.mock import Mock

import pytest
from scrapy.settings import Settings
from scrapyx_mw.addon import ScrapyxAddon
from scrapyx_mw.presets import (
    apply_downloader_middlewares,
    apply_spider_middlewares,
    default_config,
)


@pytest.mark.parametrize("mode", ["polling", "webhook", "none"])
def test_addon_composes_flags_and_preserves_explicit_entries(mode):
    settings = Settings(
        {
            "DOWNLOADER_MIDDLEWARES": {
                "custom.Middleware": 17,
                "scrapyx_mw.middlewares.session.SessionMiddleware": None,
            },
            "DOWNLOAD_HANDLERS": {"https": "custom.Handler"},
            "EXTENSIONS": {"custom.Extension": 25},
            "SCRAPYX_DEBUG_ENABLED": True,
            "SCRAPYX_PROXY_ROTATION_ENABLED": True,
            "SCRAPYX_SMART_RETRY_ENABLED": True,
            "SCRAPYX_CURL_CFFI_ENABLED": True,
            "SCRAPYX_CURL_CFFI_MIDDLEWARE_ENABLED": True,
            "SCRAPYX_CAPTCHA_ENABLED": True,
            "SCRAPYX_CAPTCHA_MODE": mode,
            "SCRAPYX_TELEMETRY_ENABLED": True,
            "SCRAPYX_GUARDRAILS_ENABLED": True,
            "SCRAPYX_LOG_REDACTION_ENABLED": True,
            "CAPTCHA_HTTP_RETRIES": 7,
        }
    )
    ScrapyxAddon.update_pre_crawler_settings(settings)
    stack = settings.getdict("DOWNLOADER_MIDDLEWARES")
    assert stack["custom.Middleware"] == 17
    assert stack["scrapyx_mw.middlewares.session.SessionMiddleware"] is None
    assert stack["scrapyx_mw.middlewares.smart_retry.SmartRetryMiddleware"] == 755
    assert settings.getdict("DOWNLOAD_HANDLERS")["https"] == "custom.Handler"
    assert settings.getdict("DOWNLOAD_HANDLERS")["http"].endswith(
        "CurlCffiDownloadHandler"
    )
    assert settings.getdict("EXTENSIONS")["custom.Extension"] == 25
    assert len(settings.getdict("EXTENSIONS")) == 5
    assert settings.getint("CAPTCHA_HTTP_RETRIES") == 7
    captcha = [name for name in stack if "captcha_" in name]
    assert len(captcha) == (0 if mode == "none" else 1)


def test_addon_defaults_and_runtime_construction():
    settings = Settings(
        {"SCRAPYX_SESSION_ENABLED": False, "SCRAPYX_API_REQUEST_ENABLED": False}
    )
    ScrapyxAddon.update_pre_crawler_settings(settings)
    assert settings.getdict("DOWNLOADER_MIDDLEWARES") == {}
    assert not settings.getbool("CAPTCHA_ENABLED")
    assert ScrapyxAddon().crawler is None
    crawler = Mock(settings=settings)
    assert ScrapyxAddon.from_crawler(crawler).crawler is crawler


@pytest.mark.parametrize("mode", ["polling", "webhook", "none"])
def test_presets_preserve_canonical_settings(mode):
    cfg = default_config(
        session=True,
        api_request=True,
        debug=True,
        captcha=mode,
        captcha_enabled=True,
        curl_cffi=True,
    )
    settings = {"CAPTCHA_API_KEY": "explicit"}
    stack = apply_downloader_middlewares(settings, cfg)
    assert settings["CAPTCHA_API_KEY"] == "explicit"
    assert settings["SCRAPYX"]["captcha"] == mode
    assert (
        stack["scrapyx_mw.middlewares.curl_cffi.CurlCffiMiddleware"]
        == cfg.prio_curl_cffi
    )
    assert len(stack) == (4 if mode == "none" else 5)
    assert apply_spider_middlewares(settings, cfg) == {}
