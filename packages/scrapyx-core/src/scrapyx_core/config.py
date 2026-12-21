from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field, field_validator


class ServiceConfig(BaseModel):
    # Endpoints deliberately remain strings rather than imposing a URL scheme.
    BASE_URL: str | None = None
    PAGE_URL: str | None = None
    API_URL: str | None = None
    TOKEN_URL: str | None = None
    SITE_KEY: str | None = None
    CAPTCHA_REQUIRED: bool = False
    HEADERS: dict[str, str] | None = None
    HTML_HEADERS: dict[str, str] | None = None
    API_HEADERS: dict[str, str] | None = None
    RECAPTCHA_INVISIBLE: bool | None = None
    RECAPTCHA_ENTERPRISE: bool | None = None

    def to_runtime_dict(self) -> dict[str, Any]:
        """Return detached runtime values; mutating headers cannot change the model."""
        return self.model_dump()


class ServiceRegistry(BaseModel):
    services: dict[str, ServiceConfig] = Field(default_factory=dict)

    @field_validator("services", mode="before")
    @classmethod
    def normalize_services(cls, value: object) -> dict[str, object]:
        if not isinstance(value, Mapping):
            raise ValueError("services must be a mapping")  # noqa: TRY004 -- Pydantic wraps ValueError
        result: dict[str, object] = {}
        for name, config in value.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("service names must be nonempty strings")
            key = name.strip().upper()
            if key in result:
                raise ValueError("service names must be unique ignoring case")
            if isinstance(config, ServiceConfig):
                result[key] = config.model_copy(deep=True)
            elif isinstance(config, Mapping):
                result[key] = dict(config)
            else:
                raise ValueError("each service must be a mapping or ServiceConfig")  # noqa: TRY004 -- Pydantic validator
        return result

    def for_spider(self, spider_name: str) -> ServiceConfig:
        from .errors import MissingServiceError

        key = spider_name.strip().upper() if isinstance(spider_name, str) else ""
        if key not in self.services:
            raise MissingServiceError(f"No service configuration for spider '{spider_name}'.")
        return self.services[key]
