"""AI_COPY_ENABLED feature flag: off = no AI step at all; on = AI provider (Anthropic) when a key is set."""
from unittest import mock

import pytest

from api.adapters.v1.ai import get_provider
from api.adapters.v1.ai.simulated import SimulatedProvider
from api.models import GenerationJob
from api.tests.conftest import upload_asset

pytestmark = pytest.mark.django_db(transaction=True)


def _create(client, asset_id, **options):
    return client.post("/api/v1/jobs/", {"asset_id": asset_id, "platform": "instagram",
                                         "format_key": "feed_square", "options": options}, format="json")


def test_config_endpoint_reports_flag_without_secrets(api, settings):
    settings.AI_COPY_ENABLED = True
    settings.ANTHROPIC_API_KEY = "sk-ant-secret-value"
    body = api.get("/api/v1/common/config/").json()["response_data"]
    assert body == {"features": {"ai_copy": {"enabled": True, "provider": "anthropic", "simulated": False}}}
    assert "secret" not in str(body)


def test_flag_on_without_key_falls_back_to_simulated(api, settings):
    settings.AI_COPY_ENABLED = True
    settings.ANTHROPIC_API_KEY = ""
    ai = api.get("/api/v1/common/config/").json()["response_data"]["features"]["ai_copy"]
    assert ai["enabled"] and ai["simulated"] and ai["reason"] == "ANTHROPIC_API_KEY not set"
    assert isinstance(get_provider(), SimulatedProvider)


def test_flag_on_with_key_uses_anthropic(settings):
    from api.adapters.v1.ai.anthropic_provider import AnthropicProvider

    settings.AI_COPY_ENABLED = True
    settings.ANTHROPIC_API_KEY = "test-key"
    assert isinstance(get_provider(), AnthropicProvider)


def test_flag_off_skips_ai_and_keeps_user_text(client_a, image_file, settings):
    settings.AI_COPY_ENABLED = False
    asset_id, _ = upload_asset(client_a, image_file, "image/png")
    with mock.patch("api.services.v1.copy.copy_service.CopyService.generate_for_job") as copy_step:
        res = _create(client_a, asset_id, overlay_text="Summer drop")
    copy_step.assert_not_called()
    job = client_a.get(f"/api/v1/jobs/{res.json()['response_data']['id']}/").json()["response_data"]
    assert job["status"] == "succeeded" and job["copy"] is None
    assert GenerationJob.objects.get(id=job["id"]).options["overlay_text"] == "Summer drop"

    res = client_a.post(f"/api/v1/jobs/{job['id']}/regenerate_copy/", {}, format="json")
    assert res.status_code == 403 and res.json()["meta"]["error_code"] == "FEATURE_DISABLED"


def test_flag_off_without_user_text_draws_nothing(client_a, image_file, settings):
    settings.AI_COPY_ENABLED = False
    asset_id, _ = upload_asset(client_a, image_file, "image/png")
    with mock.patch("api.services.v1.media.image.draw_overlay") as draw:
        res = _create(client_a, asset_id)
    assert client_a.get(f"/api/v1/jobs/{res.json()['response_data']['id']}/").json()["response_data"]["status"] \
        == "succeeded"
    draw.assert_not_called()
