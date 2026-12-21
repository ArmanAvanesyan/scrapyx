"""
ConfigValidator Extension
-------------------------
Ensures CAPTCHA-related configuration is valid before the crawler starts.

Fails fast when:
- Any spider has SERVICES[SPIDER_NAME_UPPER]["CAPTCHA_REQUIRED"] = True
  but missing SITE_KEY, or
- CAPTCHA_ENABLED=True but CAPTCHA_API_KEY missing or blank.

Usage:
  Automatically enabled by scrapyx_mw.addon.ScrapyxAddon
  or manually via settings:

  EXTENSIONS = {
      "scrapyx_mw.extensions.config_validator.ConfigValidator": 10,
  }
"""

from __future__ import annotations

import logging

from scrapy import signals
from scrapy.exceptions import NotConfigured

logger = logging.getLogger(__name__)


class ConfigValidator:
    """Fail-fast validator for CAPTCHA configuration."""

    def __init__(self, crawler):
        self.crawler = crawler
        self.settings = crawler.settings

    @classmethod
    def from_crawler(cls, crawler):
        ext = cls(crawler)
        try:
            ext.engine_started()
        except NotConfigured as error:
            raise ValueError(str(error)) from error
        crawler.signals.connect(ext.engine_started, signal=signals.engine_started)
        return ext

    def engine_started(self):
        """Run validation once engine starts but before requests are scheduled."""
        settings = self.settings

        enabled = settings.getbool("CAPTCHA_ENABLED", False)
        api_key = settings.get("CAPTCHA_API_KEY", "")
        if enabled and (not isinstance(api_key, str) or not api_key.strip()):
            raise NotConfigured(
                "CAPTCHA_ENABLED=True but CAPTCHA_API_KEY is missing or blank"
            )
        for name, raw in settings.getdict("SERVICES", {}).items():
            config = raw.model_dump() if hasattr(raw, "model_dump") else raw
            if not isinstance(config, dict):
                raise NotConfigured("SERVICES entries must be configuration mappings")
            site_key = config.get("SITE_KEY")
            if config.get("CAPTCHA_REQUIRED") and (
                not isinstance(site_key, str) or not site_key.strip()
            ):
                raise NotConfigured(
                    f"Spider '{name}' requires CAPTCHA but has no SITE_KEY defined"
                )

        logger.info("[ConfigValidator] CAPTCHA configuration validated successfully.")
