"""Extract product/media metadata from HTML: OpenGraph, Twitter cards, <title>, product JSON-LD."""
import json
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import urljoin


class _MetaParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.title = ""
        self.jsonld = []
        self._in_title = False
        self._in_jsonld = False
        self._buf = []

    def handle_starttag(self, tag, attrs):
        attrs = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").strip().lower()
            if key and "content" in attrs and key not in self.meta:
                self.meta[key] = attrs["content"].strip()
        elif tag == "title":
            self._in_title = True
        elif tag == "script" and attrs.get("type", "").lower() == "application/ld+json":
            self._in_jsonld = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld.append("".join(self._buf))

    def handle_data(self, data):
        if self._in_title and not self.title:
            self.title = data.strip()
        if self._in_jsonld:
            self._buf.append(data)


def _iter_nodes(node):
    if isinstance(node, list):
        for item in node:
            yield from _iter_nodes(item)
    elif isinstance(node, dict):
        yield node
        if "@graph" in node:
            yield from _iter_nodes(node["@graph"])


def _is_product(node):
    types = node.get("@type")
    types = types if isinstance(types, list) else [types]
    return any(str(t).lower() in ("product", "productgroup") for t in types)


def _first_image(value) -> Optional[str]:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value:
        return _first_image(value[0])
    if isinstance(value, dict):
        return value.get("url") or value.get("contentUrl")
    return None


def _offer_price(offers):
    for offer in offers if isinstance(offers, list) else [offers]:
        if isinstance(offer, dict):
            price = offer.get("price") or offer.get("lowPrice")
            if price is not None:
                return str(price), offer.get("priceCurrency", "")
    return None, ""


def parse_page(html: str, base_url: str) -> dict:
    parser = _MetaParser()
    try:
        parser.feed(html)
    except Exception:  # malformed HTML: keep what was parsed so far
        pass
    meta = parser.meta
    product = {}
    for raw in parser.jsonld:
        try:
            data = json.loads(raw.strip())
        except (ValueError, TypeError):
            continue
        for node in _iter_nodes(data):
            if _is_product(node):
                price, currency = _offer_price(node.get("offers"))
                product = {
                    "name": node.get("name"),
                    "description": node.get("description"),
                    "image": _first_image(node.get("image")),
                    "price": price,
                    "currency": currency,
                    "brand": (node.get("brand") or {}).get("name") if isinstance(node.get("brand"), dict)
                    else node.get("brand"),
                }
                break
        if product:
            break

    candidates = [product.get("image"), meta.get("og:image:secure_url"), meta.get("og:image"),
                  meta.get("twitter:image"), meta.get("twitter:image:src")]
    images = []
    for c in candidates:
        if c and isinstance(c, str):
            absolute = urljoin(base_url, c.strip())
            if absolute.startswith(("http://", "https://")) and absolute not in images:
                images.append(absolute)

    def clean(value, limit):
        return " ".join(str(value).split())[:limit] if value else ""

    return {
        "title": clean(product.get("name") or meta.get("og:title") or meta.get("twitter:title") or parser.title, 300),
        "description": clean(product.get("description") or meta.get("og:description")
                             or meta.get("twitter:description") or meta.get("description"), 1000),
        "price": clean(product.get("price"), 30),
        "currency": clean(product.get("currency"), 10),
        "brand": clean(product.get("brand"), 100),
        "site_name": clean(meta.get("og:site_name"), 100),
        "images": images[:5],
        "is_product": bool(product),
    }
