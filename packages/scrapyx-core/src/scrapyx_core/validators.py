from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from .config import ServiceRegistry


class CaptchaSettings(Protocol):
    def get(self, name: str, default: object = None) -> object: ...
    def getbool(self, name: str, default: bool = False) -> bool: ...


def _is_blank(value: str | None) -> bool:
    return value is None or not value.strip()


def validate_captcha_settings(settings: CaptchaSettings) -> Iterable[tuple[str, str]]:
    """Yield diagnostics without exposing configured secrets or performing I/O."""
    try:
        enabled = settings.getbool("CAPTCHA_ENABLED", False)
    except (TypeError, ValueError):
        yield "error", "CAPTCHA_ENABLED must be a boolean"
        return
    if not enabled:
        return
    provider = settings.get("CAPTCHA_PROVIDER", "")
    api_key = settings.get("CAPTCHA_API_KEY", "")
    if not isinstance(provider, str) or not provider.strip():
        yield "error", "CAPTCHA_ENABLED=True but CAPTCHA_PROVIDER is not set"
    elif provider.strip().lower() not in {"2captcha", "capsolver"}:
        yield "warn", "Unknown CAPTCHA_PROVIDER. Expected one of: 2captcha, capsolver"
    if not isinstance(api_key, str) or not api_key.strip():
        yield "error", "CAPTCHA_ENABLED=True but CAPTCHA_API_KEY is missing/blank"


def validate_services_registry(registry: ServiceRegistry) -> Iterable[tuple[str, str]]:
    for name, config in registry.services.items():
        if config.CAPTCHA_REQUIRED and _is_blank(config.SITE_KEY):
            yield "error", f"SERVICES[{name}]: CAPTCHA_REQUIRED=True but SITE_KEY is missing/blank"
