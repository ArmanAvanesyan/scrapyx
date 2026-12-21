"""Source metadata and tag validation; wheel checks run separately after building."""

import importlib.util
from importlib import metadata
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "version_check", ROOT / "tools/check_version_tag.py"
)
assert spec and spec.loader
version_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(version_check)


@pytest.mark.parametrize(
    "package,module,distribution",
    [
        ("scrapyx", "scrapyx", "scrapyx-pkgs"),
        ("scrapyx-core", "scrapyx_core", "scrapyx-core"),
        ("scrapyx-mw", "scrapyx_mw", "scrapyx-mw"),
    ],
)
def test_runtime_version_matches_authoritative_manifest(package, module, distribution):
    imported = __import__(module)
    expected = version_check.get_version_from_pyproject(
        ROOT / "packages" / package / "pyproject.toml"
    )
    assert imported.__version__ == metadata.version(distribution) == expected
    assert Path(imported.__file__).with_name("py.typed").is_file()


@pytest.mark.parametrize(
    "ref,expected",
    [
        ("refs/tags/v0.2.2", "0.2.2"),
        ("refs/tags/0.2.2", "0.2.2"),
        ("refs/heads/v0.2.2", None),
        ("refs/tags/v0.2.2-unrelated", None),
    ],
)
def test_only_exact_release_tag_refs_are_versions(ref, expected):
    with (
        patch.dict("os.environ", {"GITHUB_REF": ref}),
        patch("subprocess.run", side_effect=OSError),
    ):
        assert version_check.get_git_tag_version() == expected


def test_component_release_versions_are_synchronized():
    versions = {
        version_check.get_version_from_pyproject(path)
        for path in (ROOT / "packages").glob("*/pyproject.toml")
    }
    assert len(versions) == 1 and None not in versions
