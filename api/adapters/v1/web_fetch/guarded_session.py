"""
A requests Session whose connections re-validate the resolved IP at connect time and connect
to that exact validated address (TLS SNI/certificate checks still use the hostname).
Proxies from the environment are ignored so they can't be used to reach internal hosts.
"""
import socket

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import NewConnectionError

from api.adapters.v1.web_fetch.ssrf import UrlBlocked, is_public_ip, resolve_public


class _GuardedMixin:
    def _new_conn(self):
        addresses = resolve_public(self._dns_host, self.port)  # raises UrlBlocked
        timeout = self.timeout if isinstance(self.timeout, (int, float)) else 5
        last_error = None
        for address in addresses:
            try:
                sock = socket.create_connection((address, self.port), timeout=timeout,
                                                source_address=self.source_address)
                if not is_public_ip(sock.getpeername()[0]):
                    sock.close()
                    raise UrlBlocked("This address points to a private network and is not allowed.")
                return sock
            except OSError as exc:
                last_error = exc
        raise NewConnectionError(self, f"Failed to connect: {type(last_error).__name__}")


class GuardedHTTPConnection(_GuardedMixin, HTTPConnection):
    pass


class GuardedHTTPSConnection(_GuardedMixin, HTTPSConnection):
    pass


class GuardedHTTPPool(HTTPConnectionPool):
    ConnectionCls = GuardedHTTPConnection


class GuardedHTTPSPool(HTTPSConnectionPool):
    ConnectionCls = GuardedHTTPSConnection


class GuardedAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": GuardedHTTPPool, "https": GuardedHTTPSPool}


def guarded_session(user_agent: str) -> requests.Session:
    session = requests.Session()
    session.trust_env = False  # ignore HTTP(S)_PROXY / .netrc
    session.max_redirects = 0
    adapter = GuardedAdapter(max_retries=0)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update({
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,image/avif,image/webp,image/*,video/*;q=0.9,*/*;q=0.8",
        "Accept-Language": "en",
    })
    return session
