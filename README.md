# ScrapyX

ScrapyX is a monorepo with three separately built Python distributions (Python 3.10+):

| Distribution | Source directory | Import | Purpose |
| --- | --- | --- | --- |
| `scrapyx-core` | `packages/scrapyx-core` | `scrapyx_core` | Service configuration, base spiders and optional lifecycle notifications |
| `scrapyx-mw` | `packages/scrapyx-mw` | `scrapyx_mw` | Composable downloader middlewares, captcha providers and optional curl transport |
| `scrapyx-pkgs` | `packages/scrapyx` | `scrapyx` | Convenience installation of both components |

The import packages are regular Python packages, not a shared PEP 420 namespace.
See the component READMEs for configuration and APIs.

## Installation

```bash
uv pip install scrapyx-pkgs                # both core and middleware
uv pip install scrapyx-core                # core only
uv pip install scrapyx-mw                  # middleware only
uv pip install 'scrapyx-core[webhook]'      # optional HTTP notifications
uv pip install 'scrapyx-core[completion]'   # optional RabbitMQ/Redis notifications
uv pip install 'scrapyx-mw[curl-cffi]'      # optional browser impersonation
```

The umbrella extras `core`, `mw` and `minimal` remain compatibility aliases.
They do **not** remove its base dependencies: all install both components.
For a selective installation, use the component distribution directly.
The umbrella also forwards `webhook`, `completion` and `curl-cffi` extras.

Each component's `pyproject.toml` is its authoritative version. Installed
`__version__` values come from distribution metadata; all three are released
together at 0.2.2. Umbrella requirements stay within the 0.2 component series.

## Local development and verification

```bash
uv venv
uv pip install -e 'packages/scrapyx-core[webhook,completion]' -e 'packages/scrapyx-mw[curl-cffi]' -e packages/scrapyx pytest pytest-asyncio pytest-twisted pytest-cov ruff pyright mypy build twine
uv run pytest packages/scrapyx-core/tests
uv run pytest -c packages/scrapyx-mw/pyproject.toml packages/scrapyx-mw/tests tools/tests
uv run ruff check packages/scrapyx-core/src packages/scrapyx-core/tests
uv run ruff check packages/scrapyx-mw/src packages/scrapyx-mw/tests
uv run pyright --project packages/scrapyx-core/pyproject.toml packages/scrapyx-core/src
uv run pyright --project packages/scrapyx-mw/pyproject.toml packages/scrapyx-mw/src
uv run python -m build packages/scrapyx-core --outdir dist-ci
uv run python -m build packages/scrapyx-mw --outdir dist-ci
uv run python -m build packages/scrapyx --outdir dist-ci
uv run python -m twine check dist-ci/*
uv run python tools/check_artifacts.py dist-ci
```

For a local release rehearsal, set `GITHUB_REF` to the intended tag ref and run
`uv run python tools/check_version_tag.py`. It requires exactly three matching
project names and versions. Python 3.10 tooling uses `tomli` from the test dependencies.

The artifact check installs local wheels in isolated environments, checks runtime
versions and typed markers, and verifies selective and umbrella dependencies.
CI tests supported Python versions and component minimum Scrapy versions as
separate jobs. Historical endpoints use w3lib <2.4 and Twisted 23.10.0 because
old Scrapy imports private APIs removed from their current releases. Type checking uses Pyright standard mode, not strict mode.
Public packages ship `py.typed`; third-party dynamic boundaries remain annotated
with `Any` where their runtime interfaces cannot be expressed by their stubs.

No library configures the application's root logger. Enable debug logging in
your application while developing; avoid logging API keys or request payloads.

## License

This repository currently contains no license grant or license metadata.
The owner must choose and add license terms before a new public distribution
is published; no license is inferred from existing package metadata.
