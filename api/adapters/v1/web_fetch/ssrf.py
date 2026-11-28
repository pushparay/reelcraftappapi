"""
SSRF guard. A URL is only fetched when:
  - scheme is http/https and there are no credentials in it
  - the host resolves, and EVERY resolved address is public (no private, loopback,
    link-local / cloud metadata, CGNAT, multicast, reserved or unspecified ranges)
The same check runs again at connect time (GuardedSession) and for every redirect hop,
which defeats DNS rebinding and redirect-to-internal tricks.
"""
import ipaddress
import socket
from urllib.parse import urlsplit


class UrlBlocked(Exception):
    pass


_EXTRA_BLOCKED = [
    ipaddress.ip_network("100.64.0.0/10"),   # carrier-grade NAT
    ipaddress.ip_network("192.0.0.0/24"),    # IETF protocol assignments
    ipaddress.ip_network("198.18.0.0/15"),   # benchmarking
    ipaddress.ip_network("fd00:ec2::/32"),   # AWS IMDS over IPv6
]
_BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal", "metadata", "instance-data"}


def is_public_ip(value) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified):
        return False
    return not any(ip in net for net in _EXTRA_BLOCKED if net.version == ip.version)


def resolve_public(host: str, port: int):
    """Resolve host and return its addresses; raise UrlBlocked if any of them is not public."""
    if not host or host.lower().rstrip(".") in _BLOCKED_HOSTNAMES or host.lower().endswith(".internal"):
        raise UrlBlocked("This address is not allowed.")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise UrlBlocked("The website's address could not be resolved.")
    addresses = []
    for info in infos:
        addr = info[4][0]
        if not is_public_ip(addr):
            raise UrlBlocked("This address points to a private network and is not allowed.")
        if addr not in addresses:
            addresses.append(addr)
    if not addresses:
        raise UrlBlocked("The website's address could not be resolved.")
    return addresses


def validate_url(url: str):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UrlBlocked("Only http and https URLs are supported.")
    if parts.username or parts.password:
        raise UrlBlocked("URLs with credentials are not allowed.")
    host = parts.hostname
    if not host:
        raise UrlBlocked("The URL has no host.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise UrlBlocked("The URL has an invalid port.")
    return resolve_public(host, port)
