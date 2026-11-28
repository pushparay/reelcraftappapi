import socket

import pytest

from api.adapters.v1.web_fetch import ssrf
from api.adapters.v1.web_fetch.fetcher import FetchLimits, fetch
from api.adapters.v1.web_fetch.page_parser import parse_page
from api.helpers.v1.exceptions import ErrorCodes, PermanentError


@pytest.mark.parametrize("ip,public", [
    ("8.8.8.8", True), ("1.1.1.1", True), ("2606:4700:4700::1111", True),
    ("127.0.0.1", False), ("10.1.2.3", False), ("172.16.0.1", False), ("192.168.1.1", False),
    ("169.254.169.254", False), ("100.64.0.1", False), ("0.0.0.0", False), ("::1", False),
    ("fe80::1", False), ("::ffff:127.0.0.1", False), ("fd00:ec2::254", False), ("224.0.0.1", False),
])
def test_is_public_ip(ip, public):
    assert ssrf.is_public_ip(ip) is public


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.com/x", "http://localhost/", "http://127.0.0.1:8000/",
    "http://169.254.169.254/latest/meta-data/", "http://user:pw@example.com/", "http://metadata.google.internal/",
    "http://[::1]/",
])
def test_validate_url_blocks(url):
    with pytest.raises(ssrf.UrlBlocked):
        ssrf.validate_url(url)


def test_dns_pointing_to_private_ip_is_blocked(monkeypatch):
    def fake_getaddrinfo(host, port, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]
    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(ssrf.UrlBlocked):
        ssrf.validate_url("https://shop.example.com/product")


class _Resp:
    def __init__(self, status, headers=None, body=b""):
        self.status_code, self.headers, self._body = status, headers or {}, body
        self.is_redirect = status in (301, 302, 303, 307, 308)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_content(self, chunk_size):
        yield self._body

    def close(self):
        pass


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        return self.responses.pop(0)


def _public_dns(monkeypatch):
    real = socket.getaddrinfo

    def fake(host, port, *a, **k):
        if host in ("shop.example.com", "cdn.example.com"):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return real(host, port, *a, **k)
    monkeypatch.setattr(socket, "getaddrinfo", fake)


def test_redirect_to_internal_address_is_blocked(monkeypatch):
    _public_dns(monkeypatch)
    session = _Session([_Resp(302, {"Location": "http://169.254.169.254/latest/meta-data/"})])
    with pytest.raises(PermanentError) as exc:
        fetch("https://shop.example.com/p", FetchLimits(), session=session)
    assert exc.value.error_code == ErrorCodes.URL_BLOCKED
    assert len(session.calls) == 1  # the internal URL was never requested


def test_too_many_redirects(monkeypatch):
    _public_dns(monkeypatch)
    hops = [_Resp(302, {"Location": "https://shop.example.com/next"}) for _ in range(5)]
    with pytest.raises(PermanentError):
        fetch("https://shop.example.com/p", FetchLimits(max_redirects=3), session=_Session(hops))


def test_body_cap_enforced(monkeypatch):
    _public_dns(monkeypatch)
    big = _Resp(200, {"Content-Type": "image/jpeg"}, b"x" * 2000)
    with pytest.raises(PermanentError) as exc:
        fetch("https://cdn.example.com/a.jpg", FetchLimits(max_image_bytes=1000), session=_Session([big]))
    assert exc.value.error_code == ErrorCodes.TOO_LARGE


def test_parse_page_prefers_product_jsonld():
    html = """<html><head><title>Fallback title</title>
    <meta property="og:title" content="OG Title"><meta property="og:image" content="/img/og.jpg">
    <script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Product",
      "name":"Trail Runner 2","description":"Light shoe","image":["https://cdn.example.com/shoe.jpg"],
      "brand":{"@type":"Brand","name":"Acme"},"offers":{"@type":"Offer","price":"89.00","priceCurrency":"USD"}}]}
    </script></head><body></body></html>"""
    page = parse_page(html, "https://shop.example.com/p/1")
    assert page["title"] == "Trail Runner 2"
    assert page["price"] == "89.00" and page["currency"] == "USD" and page["brand"] == "Acme"
    assert page["images"][0] == "https://cdn.example.com/shoe.jpg"
    assert "https://shop.example.com/img/og.jpg" in page["images"]


def test_parse_page_og_only_and_bad_jsonld():
    html = """<meta name="twitter:image" content="https://cdn.example.com/t.png">
    <meta property="og:description" content="  Nice   thing ">
    <script type="application/ld+json">{not json</script>"""
    page = parse_page(html, "https://x.example.com/")
    assert page["images"] == ["https://cdn.example.com/t.png"]
    assert page["description"] == "Nice thing"
    assert page["is_product"] is False
