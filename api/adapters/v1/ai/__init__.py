"""
Copywriter selection (only used when the AI_COPY_ENABLED flag is on): Claude when ANTHROPIC_API_KEY is
set, otherwise the simulated provider. The job records which one produced the copy.
"""
import logging

from django.conf import settings

from api.adapters.v1.ai.base import AIProvider, CopyContext, CopyResult, CopyRulesCtx, ProviderUnavailable  # noqa
from api.adapters.v1.ai.simulated import SimulatedProvider

logger = logging.getLogger(__name__)


def get_provider() -> AIProvider:
    if settings.ANTHROPIC_API_KEY:
        from api.adapters.v1.ai.anthropic_provider import AnthropicProvider

        return AnthropicProvider(settings.ANTHROPIC_API_KEY, settings.ANTHROPIC_MODEL,
                                 settings.AI_TIMEOUT_S, settings.AI_MAX_INPUT_CHARS)
    logger.warning("AI_COPY_ENABLED is on but ANTHROPIC_API_KEY is not set; using simulated copy")
    return SimulatedProvider()
