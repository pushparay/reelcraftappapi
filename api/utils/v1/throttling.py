"""
Throttling per anonymous client id and per IP. Both apply: rotating the client id doesn't
bypass the IP limit, and many users behind one NAT don't share a client limit.
"""
from rest_framework.throttling import SimpleRateThrottle

from api.constants.headers import CLIENT_ID_HEADER


def _client_ident(request):
    value = request.headers.get(CLIENT_ID_HEADER, "").strip().lower()
    return value[:64] or None


class ClientIdRateThrottle(SimpleRateThrottle):
    scope = "client"

    def get_cache_key(self, request, view):
        ident = _client_ident(request)
        if not ident:
            return None
        return self.cache_format % {"scope": self.scope, "ident": ident}


class IpRateThrottle(SimpleRateThrottle):
    scope = "ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class JobCreateClientThrottle(ClientIdRateThrottle):
    scope = "job_create_client"


class JobCreateIpThrottle(IpRateThrottle):
    scope = "job_create_ip"


class UploadClientThrottle(ClientIdRateThrottle):
    scope = "upload_client"
