# ScrapyX changelog

## 0.3.0 (2026-12-21)

Upgrade all three distributions together. The umbrella package now requires
`scrapyx-core` and `scrapyx-mw` in the range `>=0.3.0,<0.4`. For a single
component, install it directly. The umbrella's legacy extras remain additive.

### Upgrading from 0.2.2

- Python 3.10+ is still required. Core supports Scrapy 2.9 through 2.x.
  Middleware and the umbrella require Scrapy 2.11.1 through 2.x.
- Check service files and settings before deployment. Invalid configuration
  now raises an error. Service names are case-insensitive and settings replace
  matching file entries.
- Allow time for notifications during shutdown. Scrapy now waits for the
  returned Deferreds and can observe delivery failures. Set `WEBHOOK_RETRIES`
  to the total number of attempts, including the first.
- Configure broker credentials explicitly. Redis consumers should subscribe
  to the `spider.completion` channel. RabbitMQ retains the queue of that name.

### Other changes

- Isolated per-spider state and improved resource cleanup and log redaction.
- Added typed package markers and runtime versions from installed metadata.
- Added checks for independent wheel installation, release tags and minimum
  framework versions across the supported Python test matrix.

[Compare with 0.2.2](https://github.com/ArmanAvanesyan/scrapyx/compare/v0.2.2...v0.3.0)
