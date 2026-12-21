"""Regression coverage of transport and Scrapy handler boundaries."""

from unittest.mock import Mock, patch

import pytest
from scrapy import FormRequest, Request
from scrapyx_mw.downloadhandlers.curl_cffi import CurlCffiDownloadHandler
from scrapyx_mw.middlewares.curl_cffi import CurlCffiMiddleware


@pytest.mark.parametrize("kind", [CurlCffiDownloadHandler, CurlCffiMiddleware])
def test_form_body_and_cookie_list(kind):
    request = FormRequest(
        "https://example.test",
        formdata={"a": "b c"},
        headers={"Accept": ["text/html", "application/json"]},
        cookies=[{"name": "sid", "value": "x"}],
    )
    response = Mock(
        url=request.url, status_code=200, headers={}, content=b"ok", encoding="utf-8"
    )
    module = kind.__module__
    with patch(f"{module}.curl_requests") as curl:
        curl.request.return_value = response
        if kind is CurlCffiDownloadHandler:
            instance = kind.__new__(kind)
            instance._fetch_with_curl_cffi(request, None)
        else:
            instance = kind(Mock())
            instance.process_request(request, None)
    assert (
        curl.request.call_args.kwargs["headers"]["Accept"]
        == "text/html,application/json"
    )
    assert curl.request.call_args.kwargs["data"] == b"a=b+c"
    assert curl.request.call_args.kwargs["cookies"] == request.cookies


@pytest.mark.parametrize("kind", [CurlCffiDownloadHandler, CurlCffiMiddleware])
def test_transport_failure_is_not_a_fabricated_response(kind):
    module = kind.__module__
    with patch(f"{module}.curl_requests") as curl:
        curl.request.side_effect = OSError("network down")
        instance = kind.__new__(kind)
        with pytest.raises(OSError, match="network down"):
            if kind is CurlCffiDownloadHandler:
                instance._fetch_with_curl_cffi(Request("https://example.test"), None)
            else:
                instance.process_request(Request("https://example.test"), None)


def test_modern_fallback_and_close():
    fallback = Mock()
    fallback.download_request = Mock(spec=lambda request: None, return_value="pending")

    # Real signatures are needed because dynamic mocks intentionally accept anything.
    class Modern:
        def __init__(self, crawler):
            self.crawler = crawler

        def download_request(self, request):
            return request

        def close(self):
            return "closed"

    settings = Mock()
    settings.getbool.return_value = False
    with patch("scrapyx_mw.downloadhandlers.curl_cffi.HTTP11DownloadHandler", Modern):
        handler = CurlCffiDownloadHandler(settings, crawler=Mock())
    request = Request("https://example.test")
    assert handler.download_request(request) is request
    assert handler.close() == "closed"


def test_from_crawler_constructs_with_settings():
    crawler = Mock()
    with patch.object(CurlCffiDownloadHandler, "__init__", return_value=None) as init:
        CurlCffiDownloadHandler.from_crawler(crawler)
    init.assert_called_once_with(crawler.settings, crawler)
