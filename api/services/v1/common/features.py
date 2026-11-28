"""
Feature flags, read from settings (environment variables). The UI gets the same view through
GET /api/v1/common/config/ so it can hide what is switched off.
"""
from django.conf import settings


def ai_copy_enabled() -> bool:
    return bool(settings.AI_COPY_ENABLED)


def ai_provider_status() -> dict:
    """Which copywriter will actually run: disabled, Claude, or simulated (no key)."""
    if not ai_copy_enabled():
        return {"enabled": False, "provider": None, "simulated": False}
    if settings.ANTHROPIC_API_KEY:
        return {"enabled": True, "provider": "anthropic", "simulated": False}
    return {"enabled": True, "provider": "simulated", "simulated": True, "reason": "ANTHROPIC_API_KEY not set"}


def public_config() -> dict:
    return {"features": {"ai_copy": ai_provider_status()}}
