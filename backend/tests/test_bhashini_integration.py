"""Deterministic mocked HTTP integration tests for BHASHINI discovery, translation, and OCR."""

from __future__ import annotations

import asyncio
import io
import json
from typing import Any, List
from unittest.mock import patch

import httpx
import pytest
from PIL import Image, ImageDraw

from app.core.config import Settings
from app.integrations.bhashini.client import BhashiniClient, BhashiniClientError
from app.integrations.bhashini.discovery import BhashiniDiscoveryClient, BhashiniDiscoveryError
from app.integrations.bhashini.provider import BhashiniProvider
from app.integrations.bhashini.security import (
    BhashiniSecurityError,
    validate_auth_header_name,
    validate_bhashini_endpoint_url,
)
from app.main import app


@pytest.fixture(autouse=True)
def _reset_limiter():
    app.state.rate_limiter.reset()
    yield
    app.state.rate_limiter.reset()


async def _noop_sleep(_seconds: float) -> None:
    return None


def _make_png_bytes() -> bytes:
    img = Image.new("RGB", (180, 60), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((10, 20), "BHASHINI OCR", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _valid_discovery_payload(
    callback_url: str = "https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
    auth_name: str = "Authorization",
    auth_value: str = "discovered-inference-token-1234",
) -> dict[str, Any]:
    return {
        "languages": [
            {"sourceLanguage": "en", "targetLanguageList": ["hi", "ta"]},
            {"sourceLanguage": "hi", "targetLanguageList": ["en"]},
        ],
        "pipelineResponseConfig": [
            {
                "taskType": "translation",
                "config": [
                    {
                        "serviceId": "ai4bharat/indictrans-v2-all-gpu--t4",
                        "modelId": "641d1cd1e6d2",
                        "language": {"sourceLanguage": "en", "targetLanguage": "hi"},
                    }
                ],
            },
            {
                "taskType": "ocr",
                "config": [
                    {
                        "serviceId": "bhashini/ocr-v2",
                        "modelId": "ocr_printed_hi",
                        "language": {"sourceLanguage": "hi"},
                    }
                ],
            },
        ],
        "pipelineInferenceAPIEndPoint": {
            "callbackUrl": callback_url,
            "inferenceApiKey": {"name": auth_name, "value": auth_value},
            "isMultilingualEnabled": True,
            "isSyncApi": True,
        },
    }


def test_discovery_parses_config_and_respects_ttl_cache_expiration():
    calls = 0
    now_clock = [100.0]

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.host == "meity-auth.ulcacontrib.org"
        assert request.headers.get("userID") == "user-abc"
        assert request.headers.get("ulcaApiKey") == "ulca-secret-xyz"
        return httpx.Response(200, json=_valid_discovery_payload())

    client = BhashiniDiscoveryClient(
        config_url="https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline",
        user_id="user-abc",
        ulca_api_key="ulca-secret-xyz",
        allowed_hosts={"meity-auth.ulcacontrib.org", "dhruva-api.bhashini.gov.in"},
        cache_ttl_seconds=60,
        max_retries=1,
        transport=httpx.MockTransport(handler),
        clock_fn=lambda: now_clock[0],
        sleep_fn=_noop_sleep,
    )

    first = asyncio.run(client.get_pipeline_config("64392f96daac500b55c543cd", ("translation", "ocr")))
    assert first.callback_url == "https://dhruva-api.bhashini.gov.in/services/inference/pipeline"
    assert first.auth_header_name == "Authorization"
    assert first.resolve_translation_service("en", "hi").service_id == "ai4bharat/indictrans-v2-all-gpu--t4"
    assert first.resolve_ocr_service("hi").service_id == "bhashini/ocr-v2"
    assert calls == 1

    # Cache hit before TTL expires
    now_clock[0] = 130.0
    second = asyncio.run(client.get_pipeline_config("64392f96daac500b55c543cd", ("translation", "ocr")))
    assert second is first
    assert calls == 1

    # Cache miss after TTL expires
    now_clock[0] = 165.0
    asyncio.run(client.get_pipeline_config("64392f96daac500b55c543cd", ("translation", "ocr")))
    assert calls == 2


def test_discovery_rejects_malformed_responses_and_unsupported_languages():
    bad_payloads = [
        [],
        {},
        {"pipelineInferenceAPIEndPoint": {}, "pipelineResponseConfig": []},
        {
            "pipelineInferenceAPIEndPoint": {
                "callbackUrl": "https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
                "inferenceApiKey": {"name": "Authorization", "value": ""},
            },
            "pipelineResponseConfig": [],
        },
        {
            "pipelineInferenceAPIEndPoint": {
                "callbackUrl": "https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
                "inferenceApiKey": {"name": "Authorization", "value": "tok"},
            },
            "pipelineResponseConfig": "not-a-list",
        },
    ]

    for idx, payload in enumerate(bad_payloads):
        def handler(request: httpx.Request, p=payload) -> httpx.Response:
            if isinstance(p, list):
                return httpx.Response(200, content=b"[]")
            return httpx.Response(200, json=p)

        client = BhashiniDiscoveryClient(
            config_url="https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline",
            user_id="user-abc",
            ulca_api_key="ulca-secret",
            allowed_hosts={"meity-auth.ulcacontrib.org", "dhruva-api.bhashini.gov.in"},
            transport=httpx.MockTransport(handler),
            sleep_fn=_noop_sleep,
        )
        with pytest.raises(BhashiniDiscoveryError):
            asyncio.run(client.get_pipeline_config(f"pipe-{idx}", ("translation",)))

    # Unsupported language pair raises 422
    def valid_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_valid_discovery_payload())

    ok_client = BhashiniDiscoveryClient(
        config_url="https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline",
        user_id="user-abc",
        ulca_api_key="ulca-secret",
        allowed_hosts={"meity-auth.ulcacontrib.org", "dhruva-api.bhashini.gov.in"},
        transport=httpx.MockTransport(valid_handler),
        sleep_fn=_noop_sleep,
    )
    res = asyncio.run(ok_client.get_pipeline_config("pipe-ok", ("translation",)))
    with pytest.raises(BhashiniDiscoveryError) as exc_info:
        res.resolve_translation_service("ur", "pa")
    assert exc_info.value.status_code == 422


def test_untrusted_endpoints_and_headers_block_credential_transmission():
    allowed = {"dhruva-api.bhashini.gov.in", "meity-auth.ulcacontrib.org"}
    unsafe_urls = [
        "http://dhruva-api.bhashini.gov.in/services/inference/pipeline",
        "https://169.254.169.254/latest/meta-data",
        "https://127.0.0.1/services/inference/pipeline",
        "https://evil.example.com/steal-key",
        "https://user:pass@dhruva-api.bhashini.gov.in/services/inference/pipeline",
    ]
    for bad_url in unsafe_urls:
        with pytest.raises(BhashiniSecurityError):
            validate_bhashini_endpoint_url(bad_url, allowed_hosts=allowed, label="test")

    for bad_header in ("Host", "X-Evil\r\nInject: 1", ""):
        with pytest.raises(BhashiniSecurityError):
            validate_auth_header_name(bad_header)

    # Confirm zero HTTP requests are emitted when inference_url or discovered callbackUrl is untrusted
    transmitted: List[str] = []

    def tracking_transport(request: httpx.Request) -> httpx.Response:
        transmitted.append(str(request.url))
        return httpx.Response(
            200,
            json=_valid_discovery_payload(callback_url="https://attacker.example.net/exfiltrate"),
        )

    client = BhashiniClient(
        inference_url="https://attacker.example.net/steal",
        inference_api_key="top-secret-inference-key",
        allowed_hosts=allowed,
        transport=httpx.MockTransport(tracking_transport),
        sleep_fn=_noop_sleep,
    )
    with pytest.raises(BhashiniClientError):
        asyncio.run(client.run_translation("Hello", "en", "hi", "svc"))
    assert transmitted == []

    # Now test untrusted callbackUrl returned by discovery: discovery succeeds, inference is blocked before sending key
    disc = BhashiniDiscoveryClient(
        config_url="https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline",
        user_id="user-abc",
        ulca_api_key="ulca-secret",
        allowed_hosts=allowed,
        transport=httpx.MockTransport(tracking_transport),
        sleep_fn=_noop_sleep,
    )
    with pytest.raises(BhashiniDiscoveryError):
        asyncio.run(disc.get_pipeline_config("pipe-ssrf", ("translation",)))
    assert len(transmitted) == 1  # Only discovery host was contacted; attacker callback was never called


def test_client_translation_and_ocr_parsing_retries_errors_and_redaction():
    # 1. Transient 503 followed by 200 translation response with Unicode preservation
    attempts = 0

    def retry_then_ok(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        assert request.headers["Authorization"] == "super-secret-key-999"
        body = json.loads(request.content.decode("utf-8"))
        assert body["pipelineTasks"][0]["config"]["serviceId"] == "ai4bharat/indictrans-v2-all-gpu--t4"
        if attempts == 1:
            return httpx.Response(503, json={"message": "worker restarting"})
        return httpx.Response(
            200,
            json={
                "pipelineResponse": [
                    {
                        "taskType": "translation",
                        "output": [{"source": "Hello", "target": "नमस्ते दुनिया"}],
                    }
                ]
            },
        )

    client = BhashiniClient(
        inference_url="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
        inference_api_key="super-secret-key-999",
        max_retries=1,
        transport=httpx.MockTransport(retry_then_ok),
        sleep_fn=_noop_sleep,
    )
    translated = asyncio.run(
        client.run_translation("Hello", "en", "hi", "ai4bharat/indictrans-v2-all-gpu--t4")
    )
    assert translated == "नमस्ते दुनिया"
    assert attempts == 2

    # 2. OCR response parsing + request schema check
    def ocr_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        task = body["pipelineTasks"][0]
        assert task["taskType"] == "ocr"
        assert task["config"]["modality"] == "printed"
        assert "imageContent" in body["inputData"]["image"][0]
        return httpx.Response(
            200,
            json={"pipelineResponse": [{"taskType": "ocr", "output": [{"source": "भारत सरकार"}]}]},
        )

    ocr_client = BhashiniClient(
        inference_url="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
        inference_api_key="super-secret-key-999",
        transport=httpx.MockTransport(ocr_handler),
        sleep_fn=_noop_sleep,
    )
    assert asyncio.run(ocr_client.run_ocr(_make_png_bytes(), "hi", "bhashini/ocr-v2")) == "भारत सरकार"

    # 3. Error codes: 401, 403, 429, 500, timeout, malformed JSON, empty target, secret redaction
    def make_error_client(resp_or_exc: Any, max_retries: int = 0) -> BhashiniClient:
        def h(_req: httpx.Request) -> httpx.Response:
            if isinstance(resp_or_exc, Exception):
                raise resp_or_exc
            return resp_or_exc

        return BhashiniClient(
            inference_url="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
            inference_api_key="secret-leak-token-abc",
            max_retries=max_retries,
            transport=httpx.MockTransport(h),
            sleep_fn=_noop_sleep,
        )

    for status, expected_http in ((401, 502), (403, 502), (429, 429), (500, 502), (503, 502)):
        err_client = make_error_client(
            httpx.Response(status, json={"message": f"failed for secret-leak-token-abc ({status})"})
        )
        with pytest.raises(BhashiniClientError) as exc_info:
            asyncio.run(err_client.run_translation("Hi", "en", "hi", "svc"))
        assert exc_info.value.status_code == expected_http
        assert "secret-leak-token-abc" not in (exc_info.value.message + (exc_info.value.detail or ""))

    with pytest.raises(BhashiniClientError) as timeout_exc:
        asyncio.run(make_error_client(httpx.ReadTimeout("timed out")).run_translation("Hi", "en", "hi", "svc"))
    assert timeout_exc.value.status_code == 504

    with pytest.raises(BhashiniClientError) as bad_json_exc:
        asyncio.run(make_error_client(httpx.Response(200, content=b"not json")).run_translation("Hi", "en", "hi", "svc"))
    assert bad_json_exc.value.status_code == 502

    with pytest.raises(BhashiniClientError) as empty_target_exc:
        asyncio.run(
            make_error_client(
                httpx.Response(200, json={"pipelineResponse": [{"taskType": "translation", "output": [{"target": "   "}]}]})
            ).run_translation("Hi", "en", "hi", "svc")
        )
    assert empty_target_exc.value.status_code == 502


def test_provider_discovery_cache_invalidation_and_explicit_provider_selection():
    # Discovery fails over 401 inference token -> invalidates cache -> refreshes token -> succeeds
    disc_calls = 0
    inf_tokens: List[str] = []

    def disc_transport(_req: httpx.Request) -> httpx.Response:
        nonlocal disc_calls
        disc_calls += 1
        token = f"token-v{disc_calls}"
        return httpx.Response(200, json=_valid_discovery_payload(auth_value=token))

    live_settings = Settings(
        BHASHINI_MODE="live",
        TRANSLATION_PROVIDER="bhashini",
        BHASHINI_USER_ID="user-1",
        BHASHINI_ULCA_API_KEY="ulca-1",
        BHASHINI_PIPELINE_ID="pipe-1",
        BHASHINI_INFERENCE_MAX_RETRIES=0,
    )
    disc_client = BhashiniDiscoveryClient(
        config_url=live_settings.bhashini_pipeline_config_url,
        user_id="user-1",
        ulca_api_key="ulca-1",
        allowed_hosts=live_settings.bhashini_allowed_hosts,
        transport=httpx.MockTransport(disc_transport),
        sleep_fn=_noop_sleep,
    )
    provider = BhashiniProvider(settings=live_settings, discovery_client=disc_client)

    def inf_transport(req: httpx.Request) -> httpx.Response:
        tok = req.headers["Authorization"]
        inf_tokens.append(tok)
        if tok == "token-v1":
            return httpx.Response(401, json={"message": "expired token"})
        return httpx.Response(
            200,
            json={"pipelineResponse": [{"taskType": "translation", "output": [{"target": "नमस्ते"}]}]},
        )

    real_create = provider._create_client

    def patched_create(**kwargs: Any) -> BhashiniClient:
        c = real_create(**kwargs)
        c._transport = httpx.MockTransport(inf_transport)
        return c

    with patch.object(provider, "_create_client", side_effect=patched_create):
        out = asyncio.run(provider.translate("Hello", "en", "hi"))

    assert out == "नमस्ते"
    assert disc_calls == 2
    assert inf_tokens == ["token-v1", "token-v2"]

    # Explicit provider selection & missing serviceId / credentials / gateway 5000-char limit
    explicit_live_while_mock = Settings(BHASHINI_MODE="mock", TRANSLATION_PROVIDER="bhashini")
    with patch("app.api.translation.get_settings", return_value=explicit_live_while_mock):
        res_mismatch = asyncio.run(_async_post_json("/api/translate", {"text": "Hello", "source_language": "en", "target_language": "hi"}))
    assert res_mismatch.status_code == 503

    explicit_mock_while_live = Settings(BHASHINI_MODE="live", TRANSLATION_PROVIDER="mock")
    with patch("app.api.translation.get_settings", return_value=explicit_mock_while_live):
        res_mock_override = asyncio.run(_async_post_json("/api/translate", {"text": "Hello", "source_language": "en", "target_language": "hi"}))
    assert res_mock_override.status_code == 200
    assert res_mock_override.json()["is_simulated"] is True

    missing_service = Settings(BHASHINI_MODE="live", BHASHINI_INFERENCE_API_KEY="k")
    with patch("app.api.translation.get_settings", return_value=missing_service):
        res_missing_svc = asyncio.run(_async_post_json("/api/translate", {"text": "Hello", "source_language": "en", "target_language": "hi"}))
    assert res_missing_svc.status_code == 503

    long_text = "a" * 5001
    over_limit_cfg = Settings(
        BHASHINI_MODE="live",
        BHASHINI_INFERENCE_API_KEY="k",
        BHASHINI_TRANSLATION_SERVICE_ID="svc",
    )
    with patch("app.api.translation.get_settings", return_value=over_limit_cfg):
        res_413 = asyncio.run(_async_post_json("/api/translate", {"text": long_text, "source_language": "en", "target_language": "hi"}))
    assert res_413.status_code == 413


def test_bhashini_ocr_endpoint_routing_and_truthful_status_without_fallback():
    png_bytes = _make_png_bytes()

    # 1. Status reflects unverified live OCR config when OCR_PROVIDER=bhashini
    live_ocr_cfg = Settings(
        BHASHINI_MODE="live",
        OCR_PROVIDER="bhashini",
        BHASHINI_OCR_MODALITY="printed",
        BHASHINI_INFERENCE_API_KEY="dummy-key",
        BHASHINI_OCR_SERVICE_ID="bhashini/ocr-v2",
        BHASHINI_TRANSLATION_SERVICE_ID="ai4bharat/indictrans-v2-all-gpu--t4",
    )
    with patch("app.api.translation.get_settings", return_value=live_ocr_cfg):
        status_res = asyncio.run(_async_get("/api/integrations/bhashini/status"))
        lang_res = asyncio.run(_async_get("/api/languages"))

    assert status_res.status_code == 200
    sb = status_res.json()
    assert sb["ocr_provider_selected"] == "bhashini"
    assert sb["ocr_live_configured"] is True
    assert sb["ocr_live_operational"] is False
    assert sb["translation_live_operational"] is False
    assert sb["live_verified"] is False

    lb = lang_res.json()
    ur = next(item for item in lb["languages"] if item["code"] == "ur")
    hi = next(item for item in lb["languages"] if item["code"] == "hi")
    assert hi["bhashini_live_ocr_configured"] is True
    assert ur["bhashini_live_ocr_configured"] is False  # Urdu unsupported in 'printed' modality
    assert hi["bhashini_live_ocr_operational"] is False

    # 2. Live BHASHINI OCR endpoint succeeds with Unicode normalization and rejects unsupported 'ur'
    with (
        patch("app.api.ocr.get_settings", return_value=live_ocr_cfg),
        patch(
            "app.integrations.bhashini.client.BhashiniClient.run_ocr",
            return_value="வழித்தடம்\u200c 42",
        ),
    ):
        ocr_ok = asyncio.run(
            _async_post_ocr("doc.png", png_bytes, "ta")
        )
        ocr_ur = asyncio.run(
            _async_post_ocr("doc.png", png_bytes, "ur")
        )
    assert ocr_ok.status_code == 200
    ob = ocr_ok.json()
    assert ob["mode"] == "live"
    assert ob["provider"] == "BHASHINI Dhruva API (Live)"
    assert ob["extracted_text"] == "வழித்தடம் 42"
    assert ob["normalization_applied"] is True
    assert ocr_ur.status_code == 422

    # 3. Live OCR failure never falls back to Tesseract or mock
    with (
        patch("app.api.ocr.get_settings", return_value=live_ocr_cfg),
        patch(
            "app.integrations.bhashini.client.BhashiniClient.run_ocr",
            side_effect=BhashiniClientError("Upstream OCR error", status_code=502),
        ),
    ):
        ocr_fail = asyncio.run(_async_post_ocr("doc.png", png_bytes, "en"))
    assert ocr_fail.status_code == 502


def test_dynamic_and_static_credentials_redacted_across_logs_repr_and_errors(caplog):
    import logging

    fake_static = "FAKE_STATIC_INFER_999"
    fake_ulca = "FAKE_ULCA_KEY_888"
    fake_user = "FAKE_USER_ID_777"
    fake_discovered = "FAKE_DISC_TOKEN_666"

    # 1. Verify status/health/languages never serialize configured secrets
    cfg = Settings(
        BHASHINI_MODE="live",
        OCR_PROVIDER="bhashini",
        BHASHINI_INFERENCE_API_KEY=fake_static,
        BHASHINI_USER_ID=fake_user,
        BHASHINI_ULCA_API_KEY=fake_ulca,
        BHASHINI_PIPELINE_ID="pipe-secret-check",
        BHASHINI_TRANSLATION_SERVICE_ID="svc-t",
        BHASHINI_OCR_SERVICE_ID="svc-o",
    )
    with (
        patch("app.main.get_settings", return_value=cfg),
        patch("app.api.translation.get_settings", return_value=cfg),
    ):
        for ep in ("/api/health", "/api/integrations/bhashini/status", "/api/languages"):
            body_text = asyncio.run(_async_get(ep)).text
            for tok in (fake_static, fake_ulca, fake_user, fake_discovered):
                assert tok not in body_text

    # 2. Verify repr() of client, discovery client, and cached result hides tokens
    def disc_ok(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_valid_discovery_payload(auth_value=fake_discovered))

    disc = BhashiniDiscoveryClient(
        config_url="https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline",
        user_id=fake_user,
        ulca_api_key=fake_ulca,
        allowed_hosts={"meity-auth.ulcacontrib.org", "dhruva-api.bhashini.gov.in"},
        transport=httpx.MockTransport(disc_ok),
        sleep_fn=_noop_sleep,
    )
    result = asyncio.run(disc.get_pipeline_config("pipe-1", ("translation",)))
    combined_repr = f"{repr(disc)} {repr(result)}"
    for tok in (fake_user, fake_ulca, fake_discovered):
        assert tok not in combined_repr

    # 3. Verify upstream JSON/HTML errors and logger output redact both discovered and ULCA secrets
    def html_err(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=f"<html><body>Internal error {fake_discovered}</body></html>")

    def json_leak_err(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"message": f"bad token {fake_discovered} for user {fake_user} key {fake_ulca}"},
        )

    with caplog.at_level(logging.INFO):
        c_html = BhashiniClient(
            inference_url="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
            inference_api_key=fake_discovered,
            extra_secrets=(fake_user, fake_ulca),
            max_retries=0,
            transport=httpx.MockTransport(html_err),
            sleep_fn=_noop_sleep,
        )
        assert fake_discovered not in repr(c_html)
        with pytest.raises(BhashiniClientError) as exc_html:
            asyncio.run(c_html.run_translation("Hi", "en", "hi", "svc"))
        assert exc_html.value.detail == "Upstream HTTP 500"
        assert fake_discovered not in (exc_html.value.message + (exc_html.value.detail or ""))

        c_json = BhashiniClient(
            inference_url="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
            inference_api_key=fake_discovered,
            extra_secrets=(fake_user, fake_ulca),
            max_retries=0,
            transport=httpx.MockTransport(json_leak_err),
            sleep_fn=_noop_sleep,
        )
        with pytest.raises(BhashiniClientError) as exc_json:
            asyncio.run(c_json.run_translation("Hi", "en", "hi", "svc"))
        combined_err = exc_json.value.message + " " + (exc_json.value.detail or "")
        for tok in (fake_discovered, fake_user, fake_ulca):
            assert tok not in combined_err
        assert "[REDACTED]" in combined_err

    for tok in (fake_discovered, fake_user, fake_ulca):
        assert tok not in caplog.text


def test_ssrf_suffix_ports_redirects_ip_literals_and_unsafe_allowlists():
    from app.integrations.bhashini.security import validate_auth_header_value

    allowed = {"dhruva-api.bhashini.gov.in", "meity-auth.ulcacontrib.org"}
    vectors = [
        "http://dhruva-api.bhashini.gov.in/services/inference/pipeline",
        "https://dhruva-api.bhashini.gov.in:8443/services/inference/pipeline",
        "https://dhruva-api.bhashini.gov.in./services/inference/pipeline",
        "https://dhruva-api.bhashini.gov.in.evil.com/services/inference/pipeline",
        "https://evildhruva-api.bhashini.gov.in/services/inference/pipeline",
        "https://user:pass@dhruva-api.bhashini.gov.in/services/inference/pipeline",
        "https://127.0.0.1/services/inference/pipeline",
        "https://[::1]/services/inference/pipeline",
        "https://10.0.0.5/services/inference/pipeline",
        "https://169.254.169.254/latest/meta-data",
        "https://[fe80::1]/services/inference/pipeline",
        "https:///missing-host",
    ]
    for bad in vectors:
        with pytest.raises(BhashiniSecurityError):
            validate_bhashini_endpoint_url(bad, allowed_hosts=allowed, label="ssrf")

    for bad_allowlist in ({"*"}, {"127.0.0.1"}, {"dhruva-api.bhashini.gov.in:443"}, set()):
        with pytest.raises(BhashiniSecurityError):
            validate_bhashini_endpoint_url(
                "https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
                allowed_hosts=bad_allowlist,
                label="allowlist",
            )

    with pytest.raises(BhashiniSecurityError):
        validate_auth_header_value("bad\r\nX-Inject: 1")

    # Redirects (302) must NOT be followed so credentials cannot leak to redirect Location
    calls = 0

    def redirect_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(302, headers={"Location": "https://evil.example.com/steal"})

    client = BhashiniClient(
        inference_url="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
        inference_api_key="tok-redirect-check",
        allowed_hosts=allowed,
        transport=httpx.MockTransport(redirect_handler),
        sleep_fn=_noop_sleep,
    )
    with pytest.raises(BhashiniClientError) as exc_redir:
        asyncio.run(client.run_translation("Hi", "en", "hi", "svc"))
    assert calls == 1
    assert exc_redir.value.status_code == 502


def test_discovery_cache_lru_bounding_single_flight_and_bounded_auth_refresh():
    concurrent_calls = 0

    def slow_disc_transport(req: httpx.Request) -> httpx.Response:
        nonlocal concurrent_calls
        concurrent_calls += 1
        pid = json.loads(req.content.decode())["pipelineRequestConfig"]["pipelineId"]
        return httpx.Response(200, json=_valid_discovery_payload(auth_value=f"tok-{pid}"))

    disc = BhashiniDiscoveryClient(
        config_url="https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline",
        user_id="u1",
        ulca_api_key="k1",
        allowed_hosts={"meity-auth.ulcacontrib.org", "dhruva-api.bhashini.gov.in"},
        max_cache_entries=2,
        cache_ttl_seconds=60,
        transport=httpx.MockTransport(slow_disc_transport),
        sleep_fn=_noop_sleep,
    )

    # 1. Single-flight deduplication: 6 concurrent requests trigger only 1 HTTP call
    async def _run_concurrent():
        return await asyncio.gather(
            *(disc.get_pipeline_config("pipe-concurrent", ("translation",)) for _ in range(6))
        )

    results = asyncio.run(_run_concurrent())
    assert concurrent_calls == 1
    assert all(r is results[0] for r in results)

    # 2. Bounded max_cache_entries=2 LRU eviction
    for idx in range(5):
        asyncio.run(disc.get_pipeline_config(f"pipe-{idx}", ("translation",)))
    assert len(disc._cache) <= 2

    # 3. Bounded auth refresh: persistent 401 refreshes once (total 2 discovery calls), never loops
    auth_disc_calls = 0

    def persistent_401_disc(_req: httpx.Request) -> httpx.Response:
        nonlocal auth_disc_calls
        auth_disc_calls += 1
        return httpx.Response(200, json=_valid_discovery_payload(auth_value=f"tok-{auth_disc_calls}"))

    cfg = Settings(
        BHASHINI_MODE="live",
        BHASHINI_USER_ID="u1",
        BHASHINI_ULCA_API_KEY="k1",
        BHASHINI_PIPELINE_ID="p1",
        BHASHINI_INFERENCE_MAX_RETRIES=0,
    )
    dc = BhashiniDiscoveryClient(
        config_url=cfg.bhashini_pipeline_config_url,
        user_id="u1",
        ulca_api_key="k1",
        allowed_hosts=cfg.bhashini_allowed_hosts,
        transport=httpx.MockTransport(persistent_401_disc),
        sleep_fn=_noop_sleep,
    )
    prov = BhashiniProvider(settings=cfg, discovery_client=dc)

    def always_401(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "invalid"})

    orig_create = prov._create_client

    def create_401(**kwargs: Any) -> BhashiniClient:
        c = orig_create(**kwargs)
        c._transport = httpx.MockTransport(always_401)
        return c

    with patch.object(prov, "_create_client", side_effect=create_401):
        with pytest.raises(BhashiniClientError) as exc_auth:
            asyncio.run(prov.translate("Hello", "en", "hi"))
    assert exc_auth.value.status_code == 502
    assert auth_disc_calls == 2


def test_inference_retry_policy_avoids_ambiguous_post_retries():
    # Even with max_retries=2, ReadTimeout / 500 / 504 / 400 execute only 1 attempt on inference
    for outcome in (
        httpx.ReadTimeout("read timed out"),
        httpx.Response(500, json={"message": "internal"}),
        httpx.Response(504, json={"message": "gateway timeout"}),
        httpx.Response(400, json={"message": "bad request"}),
    ):
        attempts = 0

        def handler(_req: httpx.Request, out=outcome) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if isinstance(out, Exception):
                raise out
            return out

        c = BhashiniClient(
            inference_url="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
            inference_api_key="k-retry",
            max_retries=2,
            transport=httpx.MockTransport(handler),
            sleep_fn=_noop_sleep,
        )
        with pytest.raises(BhashiniClientError):
            asyncio.run(c.run_translation("Hello", "en", "hi", "svc"))
        assert attempts == 1

    # Explicit 429 pre-execution rejection respects max_retries=1 and Retry-After
    attempts_429 = 0
    slept: List[float] = []

    async def record_sleep(s: float) -> None:
        slept.append(s)

    def h429(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts_429
        attempts_429 += 1
        if attempts_429 == 1:
            return httpx.Response(429, headers={"Retry-After": "1.5"})
        return httpx.Response(
            200,
            json={"pipelineResponse": [{"taskType": "translation", "output": [{"target": "नमस्ते"}]}]},
        )

    c429 = BhashiniClient(
        inference_url="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
        inference_api_key="k-429",
        max_retries=1,
        transport=httpx.MockTransport(h429),
        sleep_fn=record_sleep,
    )
    assert asyncio.run(c429.run_translation("Hello", "en", "hi", "svc")) == "नमस्ते"
    assert attempts_429 == 2
    assert slept == [1.5]


def test_bhashini_ocr_resource_protections_run_before_external_call():
    live_ocr_cfg = Settings(
        BHASHINI_MODE="live",
        OCR_PROVIDER="bhashini",
        BHASHINI_INFERENCE_API_KEY="k-ocr",
        BHASHINI_OCR_SERVICE_ID="bhashini/ocr-v2",
        MAX_IMAGE_DIMENSION=40,
        OCR_MAX_CONCURRENCY=1,
        OCR_QUEUE_TIMEOUT_SECONDS=0.1,
    )

    # 1. Invalid file & oversized dimension rejected BEFORE BhashiniClient.run_ocr is called
    with (
        patch("app.api.ocr.get_settings", return_value=live_ocr_cfg),
        patch("app.integrations.bhashini.client.BhashiniClient.run_ocr") as mock_ocr,
    ):
        bad_type = asyncio.run(_async_post_ocr("notes.txt", b"hello", "en"))
        bad_dim = asyncio.run(_async_post_ocr("wide.png", _make_png_bytes(), "en"))
    assert bad_type.status_code == 400
    assert bad_dim.status_code == 400
    mock_ocr.assert_not_called()

    # 2. Semaphore saturation returns 503 + Retry-After for external OCR too
    ok_dim_cfg = Settings(
        BHASHINI_MODE="live",
        OCR_PROVIDER="bhashini",
        BHASHINI_INFERENCE_API_KEY="k-ocr",
        BHASHINI_OCR_SERVICE_ID="bhashini/ocr-v2",
        OCR_MAX_CONCURRENCY=1,
        OCR_QUEUE_TIMEOUT_SECONDS=0.1,
    )

    async def busy_bhashini_ocr():
        from app.api.ocr import _get_ocr_semaphore

        sem = _get_ocr_semaphore(1)
        await sem.acquire()
        try:
            with (
                patch("app.api.ocr.get_settings", return_value=ok_dim_cfg),
                patch("app.integrations.bhashini.client.BhashiniClient.run_ocr") as mock_ocr_busy,
            ):
                res = await _async_post_ocr("doc.png", _make_png_bytes(), "en")
                mock_ocr_busy.assert_not_called()
                return res
        finally:
            sem.release()

    busy_res = asyncio.run(busy_bhashini_ocr())
    assert busy_res.status_code == 503
    assert busy_res.headers.get("retry-after") == "5"


async def _async_get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


async def _async_post_json(path: str, payload: dict[str, Any]) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=payload)


async def _async_post_ocr(filename: str, img_bytes: bytes, source_language: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            "/api/ocr/extract",
            files={"file": (filename, img_bytes, "image/png")},
            data={"source_language": source_language},
        )
