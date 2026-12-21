"""Scrapy header conversion shared by the HTTP transports."""

from scrapy.http import Headers


def as_text(headers: Headers) -> dict[str, str]:
    """Retain Scrapy's comma joining without relying on deprecated APIs."""
    if not headers:
        return {}
    if not isinstance(headers, Headers):
        return dict(headers)
    return {
        name.decode(headers.encoding, errors="replace"): b",".join(values).decode(
            headers.encoding, errors="replace"
        )
        for name, values in headers.items()
    }
