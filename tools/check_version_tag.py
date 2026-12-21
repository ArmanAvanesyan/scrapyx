"""Validate ScrapyX release identity before building distributions."""

import os
import re
import subprocess
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

PACKAGES = {
    "scrapyx": "scrapyx-pkgs",
    "scrapyx-core": "scrapyx-core",
    "scrapyx-mw": "scrapyx-mw",
}
PACKAGES_DIR = Path(__file__).resolve().parents[1] / "packages"


def get_version_from_pyproject(pyproject_path: Path) -> str | None:
    """Only project.version can identify a distribution."""
    try:
        with pyproject_path.open("rb") as stream:
            project = tomllib.load(stream).get("project")
    except (OSError, ValueError):
        return None
    if not isinstance(project, dict):
        return None
    expected = PACKAGES.get(pyproject_path.parent.name)
    if expected and project.get("name") != expected:
        return None
    version = project.get("version")
    return version if isinstance(version, str) else None


def get_git_tag_version() -> str | None:
    """A supplied Actions ref is authoritative, even on a tagged local HEAD."""
    ref = os.getenv("GITHUB_REF")
    if ref is not None:
        match = re.fullmatch(r"refs/tags/v?([0-9]+\.[0-9]+\.[0-9]+)", ref)
    else:
        try:
            tag = subprocess.check_output(
                ["git", "describe", "--tags", "--exact-match", "--abbrev=0"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            return None
        match = re.fullmatch(r"v?([0-9]+\.[0-9]+\.[0-9]+)", tag)
    return match.group(1) if match else None


def main() -> int:
    version = get_git_tag_version()
    if not version:
        print("Expected an exact release tag such as v0.3.0", file=sys.stderr)
        return 1
    paths = {p.parent.name: p for p in PACKAGES_DIR.glob("*/pyproject.toml")}
    if paths.keys() != PACKAGES.keys():
        print(f"Expected {sorted(PACKAGES)}, found {sorted(paths)}", file=sys.stderr)
        return 1
    for package, path in paths.items():
        actual = get_version_from_pyproject(path)
        if actual != version:
            print(
                f"{package}: expected {PACKAGES[package]} {version}, got {actual!r}",
                file=sys.stderr,
            )
            return 1
    print(f"All three ScrapyX manifests match {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
