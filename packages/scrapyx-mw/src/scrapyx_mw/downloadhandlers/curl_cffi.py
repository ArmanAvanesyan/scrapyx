"""
CurlCffi download handler for Scrapy.

Provides browser impersonation capabilities using curl_cffi for sites
with anti-bot protection (e.g., jobs.am).

Usage:
    Enable globally in settings:
    DOWNLOAD_HANDLERS = {
        'https': 'scrapyx_mw.downloadhandlers.curl_cffi.CurlCffiDownloadHandler',
        'http': 'scrapyx_mw.downloadhandlers.curl_cffi.CurlCffiDownloadHandler',
    }

    Or enable per-request via meta:
    request.meta['use_curl_cffi'] = True
    request.meta['curl_cffi_impersonate'] = 'chrome110'  # Optional

    To force HTTP version (e.g. HTTP/1.1 for servers with HTTP/2 issues):
    request.meta['curl_cffi_http_version'] = 'v1'  # v1, v2, v3, v3only

    For advanced options:
    request.meta['curl_cffi_curl_options'] = {CURLOPT_HTTP_VERSION: CURL_HTTP_VERSION_1_1}
"""

import inspect
import logging
from typing import Any, cast

from scrapy import Request
from scrapy.core.downloader.handlers.http11 import HTTP11DownloadHandler
from scrapy.http import Response
from scrapy.utils.defer import deferred_from_coro
from twisted.internet.defer import Deferred
from twisted.internet.threads import deferToThread

try:
    from curl_cffi import requests as curl_requests

    CURL_CFFI_AVAILABLE = True
except ImportError:
    CURL_CFFI_AVAILABLE = False
    curl_requests = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


class CurlCffiDownloadHandler:
    """
    Download handler that uses curl_cffi for browser impersonation.

    Falls back to standard HTTP11DownloadHandler if curl_cffi is not available
    or if request doesn't specify use_curl_cffi in meta.
    """

    lazy = True

    @classmethod
    def from_crawler(cls, crawler: Any) -> "CurlCffiDownloadHandler":
        """Use the supported construction hook across Scrapy versions."""
        return cls(crawler.settings, crawler)

    def __init__(self, settings, crawler=None):
        """Initialize handler."""
        handler_type = cast(Any, HTTP11DownloadHandler)
        if len(inspect.signature(HTTP11DownloadHandler.__init__).parameters) >= 3:
            self._fallback = handler_type(settings, crawler)
        else:
            if crawler is None:
                raise ValueError("crawler is required by this Scrapy version")
            self._fallback = handler_type(crawler)
        self.curl_cffi_enabled = settings.getbool("CURL_CFFI_ENABLED", False)

        if not CURL_CFFI_AVAILABLE:
            logger.warning(
                "curl_cffi not available. Install with: uv pip install curl-cffi. "
                "Falling back to standard HTTP handler."
            )

    def download_request(self, request: Request, spider=None) -> Any:
        """
        Download a request using curl_cffi if enabled, otherwise use standard handler.

        Args:
            request: Scrapy request
            spider: Spider instance

        Returns:
            Deferred that fires with Response
        """
        # Check if curl_cffi should be used for this request
        use_curl_cffi = self.curl_cffi_enabled or request.meta.get(
            "use_curl_cffi", False
        )

        if use_curl_cffi and CURL_CFFI_AVAILABLE:
            return self._download_with_curl_cffi(request, spider)
        else:
            # Use standard handler
            download = self._fallback.download_request
            if "spider" in inspect.signature(download).parameters:
                return deferred_from_coro(download(request, spider))
            return deferred_from_coro(download(request))

    def close(self) -> Any:
        """Let Scrapy close the fallback handler and its connection pool."""
        return deferred_from_coro(self._fallback.close())

    def _download_with_curl_cffi(self, request: Request, spider) -> Deferred:
        """
        Download request using curl_cffi.

        Args:
            request: Scrapy request
            spider: Spider instance

        Returns:
            Deferred that fires with Response
        """
        # Run curl_cffi request in thread pool (it's synchronous)
        return deferToThread(self._fetch_with_curl_cffi, request, spider)

    def _fetch_with_curl_cffi(self, request: Request, spider) -> Response:
        """
        Fetch request using curl_cffi (runs in thread).

        Args:
            request: Scrapy request
            spider: Spider instance

        Returns:
            Scrapy Response object
        """
        # Get impersonation target from meta or default
        impersonate = request.meta.get("curl_cffi_impersonate", "chrome110")

        # Prepare request kwargs
        kwargs: dict[str, Any] = {
            "timeout": request.meta.get("download_timeout", 180),
            "allow_redirects": True,
        }

        # Set headers
        headers = {}
        if request.headers:
            # Convert Scrapy headers to dict
            if hasattr(request.headers, "to_unicode_dict"):
                headers = request.headers.to_unicode_dict()
            else:
                headers = dict(request.headers)
        kwargs["headers"] = headers

        # Set cookies
        if request.cookies:
            kwargs["cookies"] = request.cookies

        # Scrapy encodes FormRequest fields into body; no public formdata attribute exists.
        method = request.method.upper()
        if request.body:
            kwargs["data"] = request.body

        # Pass http_version from meta if present (e.g. "v1" for HTTP/1.1)
        if "curl_cffi_http_version" in request.meta:
            kwargs["http_version"] = request.meta["curl_cffi_http_version"]

        # Pass curl_options from meta if present
        if "curl_cffi_curl_options" in request.meta:
            kwargs["curl_options"] = request.meta["curl_cffi_curl_options"]

        try:
            # Make request with curl_cffi
            if curl_requests is None:
                raise RuntimeError("curl_cffi is unavailable")
            curl_response = curl_requests.request(
                cast(Any, method), request.url, impersonate=impersonate, **kwargs
            )

            # Convert curl_cffi response to Scrapy Response
            return self._curl_response_to_scrapy_response(
                curl_response,
                request,
            )
        except Exception:
            logger.exception("curl_cffi transport failed")
            # Preserve transport failures for Scrapy retry and errback handling.
            raise

    def _curl_response_to_scrapy_response(
        self,
        curl_response,
        request: Request,
    ) -> Response:
        """
        Convert curl_cffi response to Scrapy Response.

        Args:
            curl_response: curl_cffi Response object
            request: Original Scrapy request

        Returns:
            Scrapy Response object
        """
        from scrapy.http import HtmlResponse, TextResponse

        # Determine response class based on content type
        content_type = curl_response.headers.get("content-type", "").lower()

        if "text/html" in content_type:
            response_class = HtmlResponse
        else:
            response_class = TextResponse

        # Convert headers, stripping Content-Encoding since curl_response.content is already decompressed
        # (otherwise Scrapy's HttpCompressionMiddleware tries to decompress again -> BadGzipFile)
        headers = {}
        for key, value in curl_response.headers.items():
            if key.lower() == "content-encoding":
                continue
            headers[key.encode("utf-8")] = value.encode("utf-8")

        return response_class(
            url=str(curl_response.url),
            status=curl_response.status_code,
            headers=headers,
            body=curl_response.content,
            encoding=curl_response.encoding or "utf-8",
            request=request,
        )
