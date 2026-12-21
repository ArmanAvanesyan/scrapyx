# Scrapyx local packaging and behavior alignment

Scope: local changes only; no commit, push, publication or deployment.

## Installation and versions

The umbrella distribution remains `scrapyx-pkgs` and retains its established
core-plus-middleware default. Selective installation uses `scrapyx-core` or
`scrapyx-mw` directly. Legacy umbrella `core`, `mw` and `minimal` extras remain
additive compatibility aliases. Component requirements stay within the 0.2
series. All authoritative project versions remain 0.2.2; runtime versions now
read their own installed distribution metadata. All three ship `py.typed`.

Corrected root/umbrella build paths, import topology and release-note recipes.
No license grant exists in the repository; documentation states that owner
license selection is required before a new public release.

## Behavior fixes

Core service configuration preserves model inputs, validates malformed inputs,
normalizes service names and respects settings-over-file overrides. Spider
instance state is isolated. Close-signal webhook and completion delivery returns
Deferreds observed by Scrapy, respects attempt/time limits, propagates errors,
closes resources and supports current/previous FastStream cleanup APIs. Redis
completion uses channels; RabbitMQ uses queues. Removed built-in broker admin
credentials and avoided logging broker URLs.

Middleware Pyright blanket suppressions were removed. Generator contracts and
localized third-party boundaries were corrected. The curl handler supports old
and current Scrapy construction/download/close interfaces; request body and
cookie forwarding is valid, and transport errors reach retry/errback handling.
The add-on preserves explicit entries while successfully composing defaults into
project-priority dictionaries.

Smart retry preserves attempt counts across request copies, bypasses duplicate
filtering and schedules actual cancellable backoff. Ordinary responses remain
responses. Configuration fails during extension creation; guardrails count the
correct windows and reset daily spend. Redaction supports mapping log arguments
and custom patterns. Proxy messages omit credentials.

Polling captcha waiters are independent, cancellation is isolated, and cache
state commits before waking callbacks. Provider timeouts include request and
body consumption; retries are bounded and cancellation is preserved. Errors do
not include provider URLs or credentials. Webhook mode uses the configured
provider endpoint and correctly falls back to provider polling. SQLite
transactions consume each result once across concurrent connections; database
failures are explicit. `CAPTCHA_WEBHOOK_DB_PATH` permits application-owned paths.

## Verification

- Python 3.12.13 / Scrapy 2.20.0: core **32 passed**, **98.64%** coverage;
  middleware **114 passed**, **96.51%** coverage; packaging/version **8 passed**.
- Python 3.10.20: core **32 passed** against Scrapy 2.9.0; middleware
  **114 passed** against Scrapy 2.11.1. Historical middleware dependencies use
  w3lib <2.4 and Twisted 23.10.0 because old Scrapy imports private APIs removed
  by their current releases. The original 2.11.0 minimum was impossible with
  Twisted >=23.10, so the middleware floor is corrected to 2.11.1.
- Per-package Ruff lint/format and standard Pyright pass. Core Mypy passes.
- Wheel and sdist builds for all three distributions pass; Twine checks pass.
  Default builds create wheels from the generated sdist, checking source closure.
- Isolated installation checks pin local wheel URLs, verify runtime/metadata/
  manifest version equality and typed markers, and confirm direct component
  installs contain neither their peer distribution nor optional transport
  dependencies. Optional-module imports remain usable without those dependencies.
- CI now owns both component test suites, >=80% per-component coverage gates,
  Python 3.10–3.14 jobs, historical framework jobs and artifact installation checks.

Artifacts: `/tmp/scrapyx-artifacts-reviewed` (local verification output).

## Limits

Python 3.11, 3.13 and 3.14 are configured in CI but were not executed locally.
No live brokers, external HTTP services or production workloads were used;
transports/brokers are controlled fakes and SQLite concurrency uses real files.
Notifications remain best effort, without a durable outbox. Curl middleware
remains synchronous; the download handler provides threaded execution. Proxy
health checks provide timed rehabilitation rather than live network probes.
Type checks use standard mode, not strict mode.
