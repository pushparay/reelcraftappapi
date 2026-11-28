"""Middleware that must run before Django's own (host validation, HTTPS redirect)."""
from django.http import HttpResponse

LIVENESS_PATH = "/healthz"


class LivenessMiddleware:
    """
    Answer the platform liveness probe (Render, Docker HEALTHCHECK, Caddy) without touching the database
    or validating the Host header: health checkers often call the container by an internal name or IP.
    Readiness with real dependency checks stays at /api/v1/common/health/.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == LIVENESS_PATH:
            return HttpResponse("ok", content_type="text/plain")
        return self.get_response(request)
