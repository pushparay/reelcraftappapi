from types import SimpleNamespace
from unittest import mock

import anthropic
import httpx2 as httpx
import pytest

from api.adapters.v1.ai import get_provider
from api.adapters.v1.ai.anthropic_provider import AnthropicProvider
from api.adapters.v1.ai.base import CopyContext, CopyOutput, CopyRulesCtx, ProviderUnavailable
from api.adapters.v1.ai.prompts import build_user_prompt, scrub
from api.adapters.v1.ai.simulated import SimulatedProvider
from api.helpers.v1.exceptions import RetryableError


def ctx(platform="instagram", tone="fun", **kw):
    rules = {"instagram": CopyRulesCtx(2200, 5, 10), "tiktok": CopyRulesCtx(2200, 3, 5),
             "youtube": CopyRulesCtx(5000, 3, 5, 100)}[platform]
    return CopyContext(platform=platform, platform_name=platform.title(), format_name="Post", tone=tone,
                       rules=rules, title=kw.get("title", "Trail Runner 2"),
                       description=kw.get("description", "A light running shoe with a grippy sole."),
                       price=kw.get("price", "89"), currency="USD")


def test_simulated_is_deterministic_and_marked():
    a, b = SimulatedProvider().generate_copy(ctx()), SimulatedProvider().generate_copy(ctx())
    assert a == b and a.simulated and a.provider == "simulated"
    assert all(t.startswith("#") for t in a.hashtags) and 5 <= len(a.hashtags) <= 10


@pytest.mark.parametrize("platform,max_tags", [("tiktok", 5), ("youtube", 5), ("instagram", 10)])
def test_simulated_respects_platform_rules(platform, max_tags):
    result = SimulatedProvider().generate_copy(ctx(platform))
    assert len(result.hashtags) <= max_tags
    if platform == "youtube":
        assert result.title and len(result.title) <= 100
    else:
        assert result.title == ""


def test_copy_output_normalises_hashtags():
    out = CopyOutput(hook="Hi", caption="c", hashtags=["#Shoes", "shoes", "run fast", "#a-b"], alt_text="x")
    assert out.hashtags == ["#Shoes", "#runfast", "#ab"]


def test_scrub_removes_secret_like_text_and_caps_length():
    text = scrub("contact me@example.com key sk-ABCDEFGHIJKLMNOPQRST password: hunter2 " + "x" * 5000, 200)
    assert "me@example.com" not in text and "sk-ABC" not in text and "hunter2" not in text
    assert len(text) <= 200


def test_prompt_is_platform_and_tone_aware():
    p = build_user_prompt(ctx("tiktok", "luxury"), 2000)
    assert "TikTok" in p and "3-5 hashtags" in p and "no emoji" in p


def test_falls_back_to_simulated_without_key(settings):
    settings.ANTHROPIC_API_KEY = ""
    assert isinstance(get_provider(), SimulatedProvider)


def _msg(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])


def _provider():
    return AnthropicProvider("test-key", "claude-opus-5-5", timeout_s=5)


def test_anthropic_valid_json():
    p = _provider()
    body = '{"hook":"Run lighter","caption":"Meet Trail Runner 2.","hashtags":["run"],"alt_text":"A shoe","title":""}'
    with mock.patch.object(p.client.beta.messages, "create", return_value=_msg(body)) as create:
        result = p.generate_copy(ctx())
    assert result.hook == "Run lighter" and result.provider == "anthropic:claude-opus-5-5" and not result.simulated
    kwargs = create.call_args.kwargs
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
    assert kwargs["model"] == "claude-opus-5-5"


def test_anthropic_one_repair_retry_then_success():
    p = _provider()
    good = '{"hook":"H","caption":"C","hashtags":[],"alt_text":"A","title":""}'
    with mock.patch.object(p.client.beta.messages, "create", side_effect=[_msg("not json"), _msg(good)]) as create:
        assert p.generate_copy(ctx()).hook == "H"
    assert create.call_count == 2


def test_anthropic_invalid_twice_is_provider_unavailable():
    p = _provider()
    with mock.patch.object(p.client.beta.messages, "create", side_effect=[_msg("{}"), _msg("{}")]):
        with pytest.raises(ProviderUnavailable):
            p.generate_copy(ctx())


def _status_error(cls, status):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("err", response=httpx.Response(status, request=req), body=None)


@pytest.mark.parametrize("exc", [
    _status_error(anthropic.RateLimitError, 429),
    _status_error(anthropic.InternalServerError, 500),
])
def test_anthropic_429_and_5xx_are_retryable(exc):
    p = _provider()
    with mock.patch.object(p.client.beta.messages, "create", side_effect=exc):
        with pytest.raises(RetryableError):
            p.generate_copy(ctx())


def test_anthropic_refusal_falls_back():
    p = _provider()
    with mock.patch.object(p.client.beta.messages, "create", return_value=_msg("", stop="refusal")):
        with pytest.raises(ProviderUnavailable):
            p.generate_copy(ctx())
