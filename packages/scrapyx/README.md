# scrapyx-pkgs

Convenience distribution installing both `scrapyx-core` and `scrapyx-mw`.
Requires Python 3.10+.

```bash
uv pip install scrapyx-pkgs
uv pip install 'scrapyx-pkgs[webhook,completion,curl-cffi]'
```

For selective installation use `scrapyx-core` or `scrapyx-mw` directly. Extras
are additive: legacy `core`, `mw` and `minimal` aliases still install both base
components and are retained for compatibility. No namespace-only installation
is advertised.

Implementations are imported from `scrapyx_core` and `scrapyx_mw`. The regular
`scrapyx` package exposes `__version__` from installed `scrapyx-pkgs` metadata;
it does not alias or merge the component import packages.

The component and umbrella manifests are the version source of truth and are
released together. The umbrella constrains components to the same 0.2 series.

Build from the repository root with:

```bash
python -m build packages/scrapyx --outdir dist-ci
```

No license has yet been declared in the repository. A license decision is
required before a new public release.
