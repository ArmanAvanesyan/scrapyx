from .addon import ScrapyxAddon
from .presets import (
    apply_downloader_middlewares,
    apply_spider_middlewares,
    default_config,
)

__all__ = [
    "ScrapyxAddon",
    "apply_downloader_middlewares",
    "apply_spider_middlewares",
    "default_config",
]

from importlib.metadata import version

__version__ = version("scrapyx-mw")
