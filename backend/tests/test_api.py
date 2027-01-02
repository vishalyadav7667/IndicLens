"""Automated tests for IndicLens backend API, validation, OCR, and BHASHINI adapter."""

from __future__ import annotations

import asyncio
import io
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from PIL import Image, ImageDraw

from app.api.ocr import read_upload_bounded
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


def test_bounded_upload_reader_enforces_exact_boundary_and_stops_early():
    class _ChunkedDummyUpload:
        def __init__(self, chunks: list[bytes], size: int | None = None) -> None:
            self._chunks = list(chunks)
            self.size = size
            self.reads = 0

        async def read(self, n: int = -1) -> bytes:
            self.reads += 1
            if not self._chunks:
                return b""
            return self._chunks.pop(0)

    exact = _ChunkedDummyUpload([b"a" * 512, b"b" * 512])
    data = asyncio.run(read_upload_bounded(exact, max_size_bytes=1024, chunk_size=512))  # type: ignore[arg-type]
    assert len(data) == 1024

    oversized = _ChunkedDummyUpload([b"a" * 512, b"b" * 512, b"c" * 1, b"d" * 512])
    with pytest.raises(Exception) as exc_info:
        asyncio.run(read_upload_bounded(oversized, max_size_bytes=1024, chunk_size=512))  # type: ignore[arg-type]
    assert getattr(exc_info.value, "status_code", None) == 413
    # Stopped reading at the 3rd chunk that crossed 1024 bytes without reading the 4th chunk
    assert oversized.reads == 3


def test_ocr_rejects_excessive_image_dimensions_and_decompression_bomb():
    # Minimal PNG with valid IHDR reporting 12000x100 dimensions (>10,000px limit)
    huge_dim_img = Image.new("RGB", (100, 100), color=(255, 255, 255))
    buf = io.BytesIO()
    huge_dim_img.save(buf, format="PNG")
    # Patch Settings to use smaller dimension/pixel bounds to test cleanly without allocating 12000px
    tight_settings = Settings(MAX_IMAGE_DIMENSION=50, MAX_IMAGE_PIXELS=2000)
    with patch("app.api.ocr.get_settings", return_value=tight_settings):
        res = _request(
            "POST",
            "/api/ocr/extract",
            files={"file": ("wide.png", buf.getvalue(), "image/png")},
            data={"source_language": "en"},
        )
    assert res.status_code == 400
    assert "dimensions" in res.json()["detail"]["message"].lower()

    with patch("app.services.ocr_service.Image.open", side_effect=Image.DecompressionBombError("bomb")):
        res_bomb = _request(
            "POST",
            "/api/ocr/extract",
            files={"file": ("bomb.png", buf.getvalue(), "image/png")},
            data={"source_language": "en"},
        )
    assert res_bomb.status_code == 400
    assert "decompression" in res_bomb.json()["detail"]["message"].lower()


def test_bhashini_ocr_not_reported_operational_even_when_configured():
    live_ocr_settings = Settings(
        BHASHINI_MODE="live",
        BHASHINI_INFERENCE_API_KEY="dummy-test-key",
        BHASHINI_OCR_SERVICE_ID="configured-ocr-id",
        BHASHINI_TRANSLATION_SERVICE_ID="configured-trans-id",
    )
    with patch("app.api.translation.get_settings", return_value=live_ocr_settings):
        lang_res = _request("GET", "/api/languages")
        status_res = _request("GET", "/api/integrations/bhashini/status")

    assert lang_res.status_code == 200
    lang_body = lang_res.json()
    assert lang_body["bhashini_live_ready"] is True
    assert lang_body["bhashini_ocr_live_operational"] is False
    en = next(item for item in lang_body["languages"] if item["code"] == "en")
    assert en["bhashini_live_ocr_configured"] is False
    assert en["bhashini_live_ocr_operational"] is False
    assert en["bhashini_live_translation_configured"] is True

    assert status_res.status_code == 200
    status_body = status_res.json()
    assert status_body["ocr_service_id_set"] is True
    assert status_body["ocr_adapter_implemented"] is True
    assert status_body["ocr_live_operational"] is False
    assert status_body["translation_live_configured"] is True
    assert status_body["translation_live_operational"] is False


def test_translation_rejects_same_source_and_target_language():
    res_mock = _request(
        "POST",
        "/api/translate",
        json={"text": "Hello", "source_language": "en", "target_language": "en"},
    )
    assert res_mock.status_code == 400
    assert "different" in res_mock.json()["detail"]["message"].lower()

    live_settings = Settings(
        BHASHINI_MODE="live",
        BHASHINI_INFERENCE_API_KEY="dummy-test-key",
        BHASHINI_TRANSLATION_SERVICE_ID="configured-service-id",
    )
    with (
        patch("app.api.translation.get_settings", return_value=live_settings),
        patch("app.integrations.bhashini.client.BhashiniClient.run_translation", new=AsyncMock()) as mock_live,
    ):
        res_live = _request(
            "POST",
            "/api/translate",
            json={"text": "नमस्ते", "source_language": "hi", "target_language": "hi"},
        )
    assert res_live.status_code == 400
    mock_live.assert_not_called()
