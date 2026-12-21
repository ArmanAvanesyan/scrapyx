import json
from importlib.metadata import version

import pytest
import scrapyx_core
from pydantic import ValidationError
from scrapy.settings import Settings
from scrapyx_core.config import ServiceConfig, ServiceRegistry
from scrapyx_core.errors import MissingServiceError
from scrapyx_core.loaders import load_registry_from_settings
from scrapyx_core.validators import validate_captcha_settings, validate_services_registry


def test_version_matches_distribution():
    assert scrapyx_core.__version__ == version("scrapyx-core")


def test_registry_preserves_models_and_detaches_inputs():
    config = ServiceConfig(HEADERS={"one": "two"})
    registry = ServiceRegistry(services={" demo ": config})
    assert config.HEADERS is not None
    config.HEADERS["one"] = "changed"
    runtime = registry.for_spider(" demo ").to_runtime_dict()
    assert runtime["HEADERS"] == {"one": "two"}
    runtime["HEADERS"]["one"] = "again"
    assert registry.for_spider("DEMO").HEADERS == {"one": "two"}
    with pytest.raises(MissingServiceError):
        registry.for_spider("missing")


@pytest.mark.parametrize("services", [[], {"x": 4}, {"": {}}, {1: {}}, {"x": {}, "X": {}}])
def test_registry_rejects_invalid_definitions(services):
    with pytest.raises(ValidationError):
        ServiceRegistry.model_validate({"services": services})


def test_loader_merges_canonical_settings_over_file(tmp_path, monkeypatch):
    path = tmp_path / "services.json"
    path.write_text(json.dumps({"services": {"demo": {"SITE_KEY": "file"}, "other": {}}}))
    monkeypatch.setenv("SCRAPYX_SERVICES_FILE", str(path))
    registry = load_registry_from_settings(
        Settings({"SERVICES": {"Demo": {"SITE_KEY": "settings"}}})
    )
    assert registry.for_spider("demo").SITE_KEY == "settings"
    assert registry.for_spider("other") == ServiceConfig()


def test_loader_defaults_and_invalid_files(tmp_path, monkeypatch):
    monkeypatch.delenv("SCRAPYX_SERVICES_FILE", raising=False)
    assert not load_registry_from_settings(Settings()).services
    path = tmp_path / "missing.json"
    monkeypatch.setenv("SCRAPYX_SERVICES_FILE", str(path))
    with pytest.raises(FileNotFoundError):
        load_registry_from_settings(Settings())
    path.write_text("[]")
    with pytest.raises(ValueError):
        load_registry_from_settings(Settings())
    path.write_text("{")
    with pytest.raises(json.JSONDecodeError):
        load_registry_from_settings(Settings())


@pytest.mark.parametrize(
    "settings,levels",
    [
        ({}, []),
        ({"CAPTCHA_ENABLED": "invalid"}, ["error"]),
        ({"CAPTCHA_ENABLED": True}, ["error", "error"]),
        (
            {
                "CAPTCHA_ENABLED": True,
                "CAPTCHA_PROVIDER": "private-secret",
                "CAPTCHA_API_KEY": "key",
            },
            ["warn"],
        ),
        (
            {"CAPTCHA_ENABLED": True, "CAPTCHA_PROVIDER": " CapSolver ", "CAPTCHA_API_KEY": "key"},
            [],
        ),
    ],
)
def test_captcha_diagnostics(settings, levels):
    diagnostics = list(validate_captcha_settings(Settings(settings)))
    assert [level for level, _ in diagnostics] == levels
    assert "private-secret" not in str(diagnostics)


def test_registry_captcha_requirements():
    registry = ServiceRegistry(
        services={
            "x": ServiceConfig(CAPTCHA_REQUIRED=True),
            "y": ServiceConfig(CAPTCHA_REQUIRED=True, SITE_KEY="key"),
        }
    )
    assert len(list(validate_services_registry(registry))) == 1
