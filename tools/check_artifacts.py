"""Install built wheels independently and verify their public packaging contract."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

from check_version_tag import get_version_from_pyproject

PACKAGES = {
    "scrapyx_core": "scrapyx-core",
    "scrapyx_mw": "scrapyx-mw",
    "scrapyx": "scrapyx-pkgs",
}


def check_license(wheel: Path, sdist: Path) -> None:
    expected = (Path(__file__).resolve().parents[1] / "LICENSE").read_bytes()
    with ZipFile(wheel) as archive:
        info = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        metadata = archive.read(info)
        notice = archive.read(info.removesuffix("METADATA") + "licenses/LICENSE")
    root = sdist.name.removesuffix(".tar.gz")
    with tarfile.open(sdist, "r:gz") as source:

        def read_member(name: str) -> bytes:
            stream = source.extractfile(f"{root}/{name}")
            if stream is None:
                raise ValueError(f"Missing {name} in {sdist}")
            with stream:
                return stream.read()

        source_metadata = read_member("PKG-INFO")
        if read_member("LICENSE") != expected:
            raise ValueError(f"License differs from repository in {sdist}")
    if notice != expected:
        raise ValueError(f"License differs from repository in {wheel}")
    for artifact, raw in ((wheel, metadata), (sdist, source_metadata)):
        headers = BytesParser().parsebytes(raw, headersonly=True)
        if (
            headers["License-Expression"] != "MIT"
            or headers["License-File"] != "LICENSE"
        ):
            raise ValueError(f"Incorrect license metadata in {artifact}")


def verify(directory: Path) -> None:
    wheels = list(directory.resolve().glob("*.whl"))
    if len(wheels) != 3:
        raise ValueError("Expected exactly the three ScrapyX wheels")
    for module, distribution in PACKAGES.items():
        project = "scrapyx" if distribution == "scrapyx-pkgs" else distribution
        expected = get_version_from_pyproject(
            Path(__file__).resolve().parents[1]
            / "packages"
            / project
            / "pyproject.toml"
        )
        wheel = next(
            p for p in wheels if p.name.startswith(distribution.replace("-", "_") + "-")
        )
        stem = distribution.replace("-", "_")
        check_license(wheel, wheel.parent / f"{stem}-{expected}.tar.gz")
        with tempfile.TemporaryDirectory(prefix="scrapyx-artifact-") as tmp:
            environment = Path(tmp)
            uv = shutil.which("uv")
            if uv:
                subprocess.run(
                    [uv, "venv", "--python", sys.executable, str(environment)],
                    check=True,
                )
            else:
                venv.EnvBuilder(with_pip=True).create(environment)
            python = environment / (
                "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
            )
            installer = (
                [uv, "pip", "install", "--python", str(python)]
                if uv
                else [str(python), "-m", "pip", "install"]
            )
            constraints = environment / "local-artifacts.txt"
            constraints.write_text(
                "\n".join(
                    f"{name} @ {candidate.as_uri()}"
                    for name in PACKAGES.values()
                    for candidate in wheels
                    if candidate.name.startswith(name.replace("-", "_") + "-")
                )
            )
            subprocess.run(
                [*installer, "--constraint", str(constraints), str(wheel)],
                check=True,
            )
            code = f"""
from importlib import import_module, metadata
from pathlib import Path
module = import_module({module!r})
assert module.__version__ == metadata.version({distribution!r}) == {expected!r}
assert Path(module.__file__).with_name("py.typed").is_file()
names = {{d.metadata["Name"].lower().replace("_", "-") for d in metadata.distributions()}}
if {distribution!r} == "scrapyx-pkgs":
    assert {{"scrapyx-core", "scrapyx-mw"}} <= names
else:
    if {distribution!r} == "scrapyx-core":
        extensions = import_module("scrapyx_core.extensions")
        assert extensions.WebhookExtension is None
        assert extensions.CompletionPublisherExtension is None
    else:
        import_module("scrapyx_mw.providers")
        import_module("scrapyx_mw.downloadhandlers")
    other = "scrapyx-mw" if {distribution!r} == "scrapyx-core" else "scrapyx-core"
    assert other not in names
    assert "scrapyx-pkgs" not in names
    assert not {{"httpx", "faststream", "curl-cffi", "redis"}} & names
"""
            subprocess.run([str(python), "-c", code], cwd=tmp, check=True)
        print(f"Verified independent installation: {distribution}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    verify(parser.parse_args().directory)
