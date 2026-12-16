"""Automated tests for IndicLens backend API, validation, OCR, and BHASHINI adapter."""

from __future__ import annotations

import asyncio
import io
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from PIL import Image, ImageDraw

from app.core.config import Settings
from app.integrations.bhashini.client import BhashiniClientError
from app.main import app
from app.models import LocalOCRRuntimeStatus
from app.services.ocr_service import WINDOWS_INSTALL_INSTRUCTIONS, normalize_ocr_text


def _request(method: str, url: str, **kwargs: Any) -> httpx.Response:
    async def _call() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, url, **kwargs)

    return asyncio.run(_call())


def _make_image_bytes(fmt: str = "PNG", size: tuple[int, int] = (320, 120)) -> bytes:
    img = Image.new("RGB", size, color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((20, 40), "IndicLens Test Document", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_health_endpoint():
    res = _request("GET", "/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["app"] == "IndicLens"
    assert body["bhashini_mode"] in ("mock", "live")


def test_bhashini_status_in_mock_mode():
    res = _request("GET", "/api/integrations/bhashini/status")
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "mock"
    assert body["live_ready"] is False
    assert body["credentials_configured"] is False
    assert "not configured" in body["message"].lower()


def test_languages_endpoint_reports_honest_capabilities():
    res = _request("GET", "/api/languages")
    assert res.status_code == 200
    body = res.json()
    assert "languages" in body
    assert "local_ocr" in body
    assert len(body["languages"]) >= 10
    en = next(item for item in body["languages"] if item["code"] == "en")
    assert en["tesseract_code"] == "eng"
    assert en["bhashini_live_translation_configured"] is False


def test_ocr_rejects_invalid_file_type():
    res = _request(
        "POST",
        "/api/ocr/extract",
        files={"file": ("notes.txt", b"plain text not an image", "text/plain")},
        data={"source_language": "en"},
    )
    assert res.status_code == 400
    assert "unsupported" in res.json()["detail"]["message"].lower()


def test_ocr_rejects_corrupted_image_with_png_extension():
    res = _request(
        "POST",
        "/api/ocr/extract",
        files={"file": ("fake.png", b"not-a-real-png-header", "image/png")},
        data={"source_language": "en"},
    )
    assert res.status_code == 400
    assert "invalid" in res.json()["detail"]["message"].lower()


def test_ocr_rejects_oversized_image():
    oversized = b"\x89PNG\r\n\x1a\n" + (b"0" * (10 * 1024 * 1024 + 100))
    res = _request(
        "POST",
        "/api/ocr/extract",
        files={"file": ("huge.png", oversized, "image/png")},
        data={"source_language": "en"},
    )
    assert res.status_code == 413
    assert "10 mb" in res.json()["detail"]["message"].lower()


def test_ocr_missing_tesseract_returns_useful_error():
    png_bytes = _make_image_bytes("PNG")
    missing_runtime = LocalOCRRuntimeStatus(
        tesseract_installed=False,
        tesseract_path=None,
        tesseract_version=None,
        installed_tesseract_langs=[],
        windows_install_instructions=WINDOWS_INSTALL_INSTRUCTIONS,
        indic_tessdata_instructions="install tessdata",
    )
    with patch("app.services.ocr_service.get_tesseract_runtime_status", return_value=missing_runtime):
        res = _request(
            "POST",
            "/api/ocr/extract",
            files={"file": ("doc.png", png_bytes, "image/png")},
            data={"source_language": "en"},
        )
    assert res.status_code == 503
    detail = res.json()["detail"]
    assert "tesseract ocr is not installed" in detail["message"].lower()
    assert "windows" in detail["detail"].lower()


@pytest.mark.parametrize("fmt,filename,mime", [("JPEG", "doc.jpg", "image/jpeg"), ("PNG", "doc.png", "image/png")])
def test_ocr_extract_works_with_valid_jpg_and_png_when_tesseract_present(fmt: str, filename: str, mime: str):
    img_bytes = _make_image_bytes(fmt)
    ready_runtime = LocalOCRRuntimeStatus(
        tesseract_installed=True,
        tesseract_path="tesseract",
        tesseract_version="5.4.0",
        installed_tesseract_langs=["eng"],
        windows_install_instructions=WINDOWS_INSTALL_INSTRUCTIONS,
        indic_tessdata_instructions="install tessdata",
    )
    with (
        patch("app.services.ocr_service.get_tesseract_runtime_status", return_value=ready_runtime),
        patch("app.services.ocr_service.pytesseract.image_to_string", return_value="IndicLens Test Document"),
    ):
        res = _request(
            "POST",
            "/api/ocr/extract",
            files={"file": (filename, img_bytes, mime)},
            data={"source_language": "en"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "success"
    assert body["extracted_text"] == "IndicLens Test Document"
    assert body["raw_extracted_text"] == "IndicLens Test Document"
    assert body["normalization_applied"] is False
    assert body["provider"] == "Tesseract OCR (Local)"
    assert body["mode"] == "local"
    assert body["source_language"] == "en"


def test_normalize_ocr_text_removes_spurious_tamil_zwnj_and_preserves_valid_sequences():
    raw_tamil = "வழித்தடம்\u200c 42 விரைவுப்\u200c பேருந்து புறப்படும்\u200c. ஶ்ரீ க்ஷ மூஜிட்டல்\u200c."
    normalized = normalize_ocr_text(raw_tamil, language_code="ta")
    assert "\u200c" not in normalized
    # Preserves valid Tamil pulli, vowel signs, conjuncts, and does NOT rewrite misrecognition
    assert normalized == "வழித்தடம் 42 விரைவுப் பேருந்து புறப்படும். ஶ்ரீ க்ஷ மூஜிட்டல்."


def test_normalize_ocr_text_preserves_intraword_zwj_zwnj_and_nfc():
    # Malayalam chillu uses ZWJ (U+200D) and Devanagari intra-word ZWNJ suppresses ligature
    sample_ml = "അവൻ\u200d"
    assert normalize_ocr_text(sample_ml, language_code="ml") == sample_ml
    sample_hi = "क्\u200cष"
    assert normalize_ocr_text(sample_hi, language_code="hi") == sample_hi
    # Decomposed Tamil two-part vowel sign (U+0BC6 + U+0BBE -> U+0BCA 'ொ') normalizes to NFC
    decomposed = "க\u0bc6\u0bbeண்டு"
    assert normalize_ocr_text(decomposed, language_code="ta") == "கொண்டு"


def test_ocr_response_preserves_raw_and_normalized_text():
    img_bytes = _make_image_bytes("PNG")
    ready_runtime = LocalOCRRuntimeStatus(
        tesseract_installed=True,
        tesseract_path="tesseract",
        tesseract_version="5.5.3",
        installed_tesseract_langs=["tam"],
        windows_install_instructions=WINDOWS_INSTALL_INSTRUCTIONS,
        indic_tessdata_instructions="install tessdata",
    )
    raw_with_zwnj = "கட்டணம்\u200c மூஜிட்டல்\u200c."
    with (
        patch("app.services.ocr_service.get_tesseract_runtime_status", return_value=ready_runtime),
        patch("app.services.ocr_service.pytesseract.image_to_string", return_value=raw_with_zwnj),
    ):
        res = _request(
            "POST",
            "/api/ocr/extract",
            files={"file": ("ta.png", img_bytes, "image/png")},
            data={"source_language": "ta"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["raw_extracted_text"] == raw_with_zwnj
    assert body["extracted_text"] == "கட்டணம் மூஜிட்டல்."
    assert body["normalization_applied"] is True


def test_ocr_rejects_uninstalled_language_pack():
    img_bytes = _make_image_bytes("PNG")
    partial_runtime = LocalOCRRuntimeStatus(
        tesseract_installed=True,
        tesseract_path="tesseract",
        tesseract_version="5.4.0",
        installed_tesseract_langs=["eng"],
        windows_install_instructions=WINDOWS_INSTALL_INSTRUCTIONS,
        indic_tessdata_instructions="install tessdata",
    )
    with patch("app.services.ocr_service.get_tesseract_runtime_status", return_value=partial_runtime):
        res = _request(
            "POST",
            "/api/ocr/extract",
            files={"file": ("doc.png", img_bytes, "image/png")},
            data={"source_language": "hi"},
        )
    assert res.status_code == 422
    assert "hin" in res.json()["detail"]["message"].lower()


def test_translation_mock_mode_explicitly_labeled_simulated():
    res = _request(
        "POST",
        "/api/translate",
        json={"text": "Public transport schedule", "source_language": "en", "target_language": "hi"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "mock"
    assert body["is_simulated"] is True
    assert "DEMO / SIMULATED" in body["translated_text"]
    assert "not configured yet" in body["disclaimer"].lower()


def test_translation_live_mode_does_not_fallback_to_mock_when_unconfigured():
    live_settings = Settings(BHASHINI_MODE="live", BHASHINI_INFERENCE_API_KEY="", BHASHINI_TRANSLATION_SERVICE_ID="")
    with patch("app.api.translation.get_settings", return_value=live_settings):
        res = _request(
            "POST",
            "/api/translate",
            json={"text": "Hello", "source_language": "en", "target_language": "hi"},
        )
    assert res.status_code == 503
    assert "not configured" in res.json()["detail"]["message"].lower()


def test_translation_live_mode_upstream_error_propagates_without_mock_fallback():
    live_settings = Settings(
        BHASHINI_MODE="live",
        BHASHINI_INFERENCE_API_KEY="dummy-test-key",
        BHASHINI_TRANSLATION_SERVICE_ID="configured-service-id",
    )
    with (
        patch("app.api.translation.get_settings", return_value=live_settings),
        patch(
            "app.integrations.bhashini.client.BhashiniClient.run_translation",
            new=AsyncMock(side_effect=BhashiniClientError("Upstream error", status_code=502)),
        ),
    ):
        res = _request(
            "POST",
            "/api/translate",
            json={"text": "Hello", "source_language": "en", "target_language": "hi"},
        )
    assert res.status_code == 502
