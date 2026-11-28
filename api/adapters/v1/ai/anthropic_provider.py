"""
Claude copywriting via the official Anthropic SDK.

- structured output (output_config.format json_schema) + pydantic validation, one repair retry
- low effort: short copywriting doesn't benefit from deep reasoning, and keeps latency low
- server-side refusal fallbacks enabled ("default" routing)
- SDK retries disabled: the job layer owns retries (429/5xx/network -> RetryableError)
"""
import base64
import json
import logging

import anthropic
from pydantic import ValidationError

from api.adapters.v1.ai.base import AIProvider, CopyContext, CopyOutput, ProviderUnavailable, apply_rules
from api.adapters.v1.ai.prompts import COPY_SCHEMA, SYSTEM_PROMPT, VISION_PROMPT, build_user_prompt, repair_prompt
from api.helpers.v1.exceptions import ErrorCodes, PermanentError, RetryableError

logger = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(AIProvider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str, timeout_s: int = 20, max_input_chars: int = 2000):
        self.model = model
        self.max_input_chars = max_input_chars
        self.client = anthropic.Anthropic(api_key=api_key, timeout=float(timeout_s), max_retries=0)

    # --- low level ---------------------------------------------------------------------
    def _create(self, messages, max_tokens=2000, json_output=True):
        kwargs = dict(
            model=self.model,
            max_tokens=max_tokens,
            system=SYSTEM_PROMPT,
            messages=messages,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config={"effort": "low"},
        )
        if json_output:
            kwargs["output_config"]["format"] = {"type": "json_schema", "schema": COPY_SCHEMA}
        try:
            response = self.client.beta.messages.create(**kwargs)
        except anthropic.RateLimitError:
            raise RetryableError("The AI service is busy. Retrying shortly.", error_code=ErrorCodes.AI_PROVIDER,
                                 internal="anthropic 429")
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.NotFoundError) as exc:
            raise ProviderUnavailable(f"anthropic config error: {type(exc).__name__}")
        except anthropic.BadRequestError as exc:
            raise ProviderUnavailable(f"anthropic bad request: {exc.message[:200]}")
        except anthropic.APITimeoutError:
            raise RetryableError("The AI service timed out.", error_code=ErrorCodes.AI_PROVIDER,
                                 internal="anthropic timeout")
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise RetryableError("The AI service is temporarily unavailable.",
                                     error_code=ErrorCodes.AI_PROVIDER, internal=f"anthropic {exc.status_code}")
            raise PermanentError("The AI service rejected the request.", error_code=ErrorCodes.AI_PROVIDER,
                                 internal=f"anthropic {exc.status_code}")
        except anthropic.APIConnectionError:
            raise RetryableError("Could not reach the AI service.", error_code=ErrorCodes.AI_PROVIDER,
                                 internal="anthropic connection")

        if response.stop_reason == "refusal":
            raise ProviderUnavailable("anthropic refused the request")
        text = next((b.text for b in response.content if b.type == "text"), "")
        return text, response.stop_reason

    @staticmethod
    def _image_block(jpeg: bytes):
        return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.standard_b64encode(jpeg).decode("ascii")}}

    # --- interface ---------------------------------------------------------------------
    def describe_image(self, ctx: CopyContext) -> str:
        if not ctx.image_jpeg:
            return ""
        text, _ = self._create(
            [{"role": "user", "content": [self._image_block(ctx.image_jpeg), {"type": "text", "text": VISION_PROMPT}]}],
            max_tokens=1000, json_output=False,
        )
        return " ".join(text.split())[:600]

    def generate_copy(self, ctx: CopyContext):
        messages = [{"role": "user", "content": build_user_prompt(ctx, self.max_input_chars)}]
        raw, _ = self._create(messages)
        try:
            output = CopyOutput(**json.loads(raw))
        except (ValueError, ValidationError, TypeError) as exc:
            logger.info("AI output invalid, attempting one repair: %s", type(exc).__name__)
            messages += [{"role": "assistant", "content": raw or "{}"},
                         {"role": "user", "content": repair_prompt(raw, str(exc))}]
            raw, _ = self._create(messages)
            try:
                output = CopyOutput(**json.loads(raw))
            except (ValueError, ValidationError, TypeError):
                raise ProviderUnavailable("anthropic returned invalid JSON twice")
        return apply_rules(output, ctx.rules, provider=f"anthropic:{self.model}", simulated=False)
