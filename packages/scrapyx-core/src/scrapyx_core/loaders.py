from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import Protocol

from .config import ServiceConfig, ServiceRegistry


class RegistrySettings(Protocol):
    def get(self, name: str, default: object = None) -> object: ...


def _coerce_raw_services(raw: object) -> dict[str, ServiceConfig]:
    """Validate before merging so normalized settings keys override file keys."""
    return ServiceRegistry.model_validate({"services": raw}).services


def load_registry_from_settings(settings: RegistrySettings) -> ServiceRegistry:
    """Merge optional JSON services and Scrapy SERVICES (settings win by service).

    A configured missing/unreadable file or malformed mapping is a configuration
    error, rather than silently creating empty service definitions.
    """
    file_services: dict[str, ServiceConfig] = {}
    file_path = os.getenv("SCRAPYX_SERVICES_FILE")
    if file_path:
        with open(file_path, encoding="utf-8") as file:
            raw = json.load(file)
        if not isinstance(raw, Mapping):
            raise ValueError("service configuration file must contain an object")
        file_services = _coerce_raw_services(raw.get("services", raw))
    raw_settings = settings.get("SERVICES", {})
    settings_services = _coerce_raw_services({} if raw_settings is None else raw_settings)
    return ServiceRegistry(services={**file_services, **settings_services})
