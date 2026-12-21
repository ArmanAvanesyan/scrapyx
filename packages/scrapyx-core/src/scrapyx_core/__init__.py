from importlib.metadata import version

from . import validators
from .base import BaseServiceSpider
from .config import ServiceConfig, ServiceRegistry
from .loaders import load_registry_from_settings

__all__ = [
    "BaseServiceSpider",
    "ServiceConfig",
    "ServiceRegistry",
    "__version__",
    "load_registry_from_settings",
    "validators",
]

__version__ = version("scrapyx-core")
