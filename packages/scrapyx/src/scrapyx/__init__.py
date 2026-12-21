"""ScrapyX convenience distribution; implementations use scrapyx_core/scrapyx_mw.

This regular package is not a PEP 420 namespace. Installing scrapyx-pkgs installs
both component distributions; install a component directly for selective use.
"""

from importlib.metadata import version

__version__ = version("scrapyx-pkgs")
