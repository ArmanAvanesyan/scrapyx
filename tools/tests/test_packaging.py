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
    with patch.dict("os.environ", {"GITHUB_REF": ref}):
        assert version_check.get_git_tag_version() == expected


def test_component_release_versions_are_synchronized():
    versions = {
        version_check.get_version_from_pyproject(path)
        for path in (ROOT / "packages").glob("*/pyproject.toml")
    }
    assert len(versions) == 1 and None not in versions


@pytest.fixture
def release_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(version_check, "PACKAGES_DIR", tmp_path)
    monkeypatch.setenv("GITHUB_REF", "refs/tags/v0.2.2")
    for directory, name in version_check.PACKAGES.items():
        path = tmp_path / directory / "pyproject.toml"
        path.parent.mkdir()
        path.write_text(f'[project]\nname = "{name}"\nversion = "0.2.2"\n')
    return tmp_path


def test_exact_release_accepts_all_three_manifests(release_tree):
    assert version_check.main() == 0


@pytest.mark.parametrize("ref", ["refs/heads/main", "refs/tags/v0.2.2-preview", ""])
def test_invalid_actions_ref_cannot_fall_back_to_tagged_head(
    release_tree, monkeypatch, ref
):
    monkeypatch.setenv("GITHUB_REF", ref)
    with patch.object(
        version_check.subprocess, "check_output", return_value="v0.2.2"
    ) as git:
        assert version_check.main() == 1
        git.assert_not_called()


def test_local_tag_when_no_actions_ref(release_tree, monkeypatch):
    monkeypatch.delenv("GITHUB_REF")
    with patch.object(
        version_check.subprocess, "check_output", return_value="v0.2.2\n"
    ):
        assert version_check.main() == 0


@pytest.mark.parametrize(
    "problem", ["missing", "extra", "name", "version", "other-table", "invalid"]
)
def test_invalid_release_manifest_fails_closed(release_tree, problem):
    path = release_tree / "scrapyx-core" / "pyproject.toml"
    if problem == "missing":
        path.unlink()
    elif problem == "extra":
        other = release_tree / "extra" / "pyproject.toml"
        other.parent.mkdir()
        other.write_text(path.read_text())
    elif problem == "name":
        path.write_text(path.read_text().replace("scrapyx-core", "scrapyx-mw"))
    elif problem == "version":
        path.write_text(path.read_text().replace("0.2.2", "0.2.3"))
    elif problem == "other-table":
        path.write_text(
            path.read_text().replace("version =", "[tool.example]\nversion =")
        )
    else:
        path.write_text("[project")
    assert version_check.main() == 1
