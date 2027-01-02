"""Automated tests for IndicLens backend API, validation, OCR, and BHASHINI adapter."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from PIL import Image, ImageDraw

from app.api.ocr import read_upload_bounded
from app.core.config import Settings
from app.core.security import RequestSizeLimitMiddleware, resolve_client_ip
from app.integrations.bhashini.client import BhashiniClientError
from app.main import app
from app.models import LocalOCRRuntimeStatus
from app.services.ocr_service import WINDOWS_INSTALL_INSTRUCTIONS, normalize_ocr_text


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    app.state.rate_limiter.reset()
    yield
    app.state.rate_limiter.reset()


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


def test_security_headers_present_on_api_responses():
    res = _request("GET", "/api/health")
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert res.headers.get("cache-control") == "no-store"


def test_request_size_middleware_rejects_oversized_content_length_and_streaming():
    small_settings = Settings(
        MAX_UPLOAD_SIZE_MB=1,
        MAX_MULTIPART_OVERHEAD_BYTES=16_384,
        MAX_JSON_BODY_BYTES=4_096,
    )

    downstream_bytes = 0

    async def dummy_downstream(scope, receive, send):
        nonlocal downstream_bytes
        while True:
            msg = await receive()
            if msg["type"] == "http.request":
                downstream_bytes += len(msg.get("body", b""))
                if not msg.get("more_body", False):
                    break
            elif msg["type"] == "http.disconnect":
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}", "more_body": False})

    mw = RequestSizeLimitMiddleware(dummy_downstream, settings_provider=lambda: small_settings)

    async def run_asgi_request(path: str, headers: list[tuple[bytes, bytes]], chunks: list[bytes]):
        sent: list[dict[str, Any]] = []
        queue = [{"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)]
        if not queue:
            queue = [{"type": "http.request", "body": b"", "more_body": False}]

        async def receive():
            return queue.pop(0) if queue else {"type": "http.disconnect"}

        async def send(msg):
            sent.append(msg)

        scope = {"type": "http", "method": "POST", "path": path, "headers": headers}
        await mw(scope, receive, send)
        return sent

    # 1. Explicit oversized Content-Length rejected immediately
    sent_cl = asyncio.run(
        run_asgi_request(
            "/api/translate",
            [(b"content-length", b"99999")],
            [b"{}"],
        )
    )
    assert sent_cl[0]["status"] == 413

    # 2. Missing Content-Length streaming body rejected as soon as threshold exceeded
    oversized_chunks = [b"x" * 2500, b"y" * 2500]
    sent_stream = asyncio.run(run_asgi_request("/api/translate", [], oversized_chunks))
    assert sent_stream[0]["status"] == 413
    assert downstream_bytes <= 4_096

    # 3. Invalid Content-Length rejected with 400
    sent_bad_cl = asyncio.run(
        run_asgi_request("/api/translate", [(b"content-length", b"not-a-number")], [b"{}"])
    )
    assert sent_bad_cl[0]["status"] == 400


def test_app_rejects_oversized_translate_json_before_handler():
    huge_payload = '{"text":"' + ("a" * 300_000) + '","source_language":"en","target_language":"hi"}'
    res = _request(
        "POST",
        "/api/translate",
        content=huge_payload.encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 413
    assert "exceeds" in res.json()["detail"]["message"].lower()


def test_rate_limit_middleware_returns_429_with_retry_after():
    from app.core.security import RateLimitMiddleware

    tight_settings = Settings(
        RATE_LIMIT_ENABLED=True,
        RATE_LIMIT_WINDOW_SECONDS=60,
        RATE_LIMIT_TRANSLATE_REQUESTS=2,
    )

    calls = 0

    async def ok_app(scope, receive, send):
        nonlocal calls
        calls += 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}", "more_body": False})

    rl = RateLimitMiddleware(ok_app, settings_provider=lambda: tight_settings)

    async def invoke():
        sent: list[dict[str, Any]] = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(msg):
            sent.append(msg)

        await rl(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/translate",
                "headers": [],
                "client": ("203.0.113.10", 12345),
            },
            receive,
            send,
        )
        return sent

    r1 = asyncio.run(invoke())
    r2 = asyncio.run(invoke())
    r3 = asyncio.run(invoke())
    assert r1[0]["status"] == 200
    assert r2[0]["status"] == 200
    assert r3[0]["status"] == 429
    header_map = dict(r3[0]["headers"])
    assert int(header_map[b"retry-after"]) >= 1
    assert header_map[b"x-ratelimit-remaining"] == b"0"
    assert calls == 2


def test_resolve_client_ip_ignores_untrusted_forwarded_headers():
    untrusted_cfg = Settings(TRUST_PROXY_HEADERS=False, TRUSTED_PROXY_IPS="")
    assert (
        resolve_client_ip([(b"x-forwarded-for", b"1.2.3.4")], "198.51.100.5", untrusted_cfg)
        == "198.51.100.5"
    )

    partial_cfg = Settings(TRUST_PROXY_HEADERS=True, TRUSTED_PROXY_IPS="127.0.0.1")
    # Spoofed peer not in TRUSTED_PROXY_IPS -> still ignores X-Forwarded-For
    assert (
        resolve_client_ip([(b"x-forwarded-for", b"1.2.3.4")], "198.51.100.5", partial_cfg)
        == "198.51.100.5"
    )
    # Trusted proxy peer -> extracts real client IP skipping trusted proxies right-to-left
    assert (
        resolve_client_ip(
            [(b"x-forwarded-for", b"203.0.113.9, 127.0.0.1")],
            "127.0.0.1",
            partial_cfg,
        )
        == "203.0.113.9"
    )

    cidr_cfg = Settings(TRUST_PROXY_HEADERS=True, TRUSTED_PROXY_IPS="172.16.0.0/12")
    assert (
        resolve_client_ip(
            [(b"x-forwarded-for", b"198.51.100.77, 172.18.0.4")],
            "172.18.0.5",
            cidr_cfg,
        )
        == "198.51.100.77"
    )


def _levenshtein_distance(seq_a, seq_b) -> int:
    """Compute Levenshtein edit distance for sequences of characters or tokens."""
    dp = list(range(len(seq_b) + 1))
    for i, item_a in enumerate(seq_a, start=1):
        next_dp = [i]
        for j, item_b in enumerate(seq_b, start=1):
            cost = 0 if item_a == item_b else 1
            next_dp.append(min(dp[j] + 1, next_dp[j - 1] + 1, dp[j - 1] + cost))
        dp = next_dp
    return dp[-1]


def _compute_ocr_metrics(extracted_text: str, ground_truth: str) -> tuple[float, float, float]:
    """Return (CER, WER, ground_truth_token_recall) after Unicode NFC & whitespace normalization."""
    import unicodedata

    norm_pred = unicodedata.normalize("NFC", " ".join(extracted_text.split()))
    norm_ref = unicodedata.normalize("NFC", " ".join(ground_truth.split()))
    cer = _levenshtein_distance(norm_pred, norm_ref) / max(1, len(norm_ref))
    pred_words = norm_pred.split()
    ref_words = norm_ref.split()
    wer = _levenshtein_distance(pred_words, ref_words) / max(1, len(ref_words))
    pred_word_set = set(pred_words)
    ref_word_set = set(ref_words)
    token_recall = len(pred_word_set & ref_word_set) / max(1, len(ref_word_set))
    return cer, wer, token_recall


def test_ocr_sample_notices_english_hindi_tamil():
    import unicodedata
    from app.core.config import get_settings
    from app.services.ocr_service import get_tesseract_runtime_status

    runtime = get_tesseract_runtime_status(get_settings())
    if not runtime.tesseract_installed:
        pytest.skip("Tesseract OCR not installed")

    repo_root = Path(__file__).resolve().parents[2]
    cases = [
        (
            "en",
            "eng",
            "sample_notice_en.png",
            "MUNICIPAL TRANSPORT NOTICE\nRoute 42 Express will depart at 08:30 AM.\nCarry exact change or digital pass.",
            lambda ch: "A" <= ch <= "Z" or "a" <= ch <= "z",
            50,
            0.05,
            0.10,
        ),
        (
            "hi",
            "hin",
            "sample_notice_hi.png",
            "नगर परिवहन सूचना\nरूट 42 एक्सप्रेस बस सुबह 08:30 बजे रवाना होगी।\nकृपया सही किराया या डिजिटल पास साथ रखें।",
            lambda ch: "\u0900" <= ch <= "\u097f",
            50,
            0.08,
            0.15,
        ),
        (
            "ta",
            "tam",
            "sample_notice_ta.png",
            "நகராட்சி போக்குவரத்து அறிவிப்பு\nவழித்தடம் 42 விரைவுப் பேருந்து காலை 08:30 மணிக்கு புறப்படும்.\nசரியான கட்டணம் அல்லது டிஜிட்டல் பயண அட்டையை கொண்டு\nவாருங்கள்.",
            lambda ch: "\u0b80" <= ch <= "\u0bff",
            80,
            0.10,
            0.20,
        ),
    ]
    for code, tess_code, filename, ground_truth, script_pred, min_script_chars, max_cer, max_wer in cases:
        if tess_code not in runtime.installed_tesseract_langs:
            pytest.skip(f"Language pack '{tess_code}' not installed")
        sample_path = repo_root / "sample_images" / filename
        if not sample_path.is_file():
            pytest.skip(f"Sample image missing: {sample_path}")
        res = _request(
            "POST",
            "/api/ocr/extract",
            files={"file": (filename, sample_path.read_bytes(), "image/png")},
            data={"source_language": code},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        assert body["source_language"] == code
        assert body["tesseract_lang"] == tess_code
        assert body["provider"] == "Tesseract OCR (Local)"
        assert body["mode"] == "local"

        extracted = body["extracted_text"]
        assert extracted.strip()
        assert extracted == unicodedata.normalize("NFC", extracted)
        assert "\u200c" not in extracted
        assert "\u200b" not in extracted
        assert "\ufeff" not in extracted

        script_chars = sum(1 for ch in extracted if script_pred(ch))
        assert script_chars >= min_script_chars, (
            f"{code} expected >= {min_script_chars} script chars, got {script_chars}: {extracted!r}"
        )
        assert "42" in extracted and "08:30" in extracted, f"{code} missing numeric tokens: {extracted!r}"

        cer, wer, token_recall = _compute_ocr_metrics(extracted, ground_truth)
        assert cer <= max_cer, f"{code} CER {cer:.4f} exceeded {max_cer:.4f}: {extracted!r}"
        assert wer <= max_wer, f"{code} WER {wer:.4f} exceeded {max_wer:.4f}: {extracted!r}"
        assert token_recall >= 0.75, f"{code} token recall {token_recall:.2f} too low: {extracted!r}"


def test_ocr_timeout_and_concurrency_controls():
    img_bytes = _make_image_bytes("PNG")
    timeout_settings = Settings(OCR_TIMEOUT_SECONDS=1.0, TESSERACT_CMD="")
    mock_runtime = LocalOCRRuntimeStatus(
        tesseract_installed=True,
        tesseract_path="tesseract",
        tesseract_version="5.5.3",
        installed_tesseract_langs=["eng"],
        windows_install_instructions=WINDOWS_INSTALL_INSTRUCTIONS,
        indic_tessdata_instructions="install",
    )

    with (
        patch("app.api.ocr.get_settings", return_value=timeout_settings),
        patch("app.services.ocr_service.get_tesseract_runtime_status", return_value=mock_runtime),
        patch("app.services.ocr_service.pytesseract.image_to_string", side_effect=RuntimeError("Tesseract process timeout")),
    ):
        res_timeout = _request(
            "POST",
            "/api/ocr/extract",
            files={"file": ("doc.png", img_bytes, "image/png")},
            data={"source_language": "en"},
        )
    assert res_timeout.status_code == 504
    assert "timed out" in res_timeout.json()["detail"]["message"].lower()

    busy_settings = Settings(OCR_MAX_CONCURRENCY=1, OCR_QUEUE_TIMEOUT_SECONDS=0.1)

    async def run_busy_concurrency():
        from app.api.ocr import _get_ocr_semaphore

        sem = _get_ocr_semaphore(1)
        await sem.acquire()
        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                with patch("app.api.ocr.get_settings", return_value=busy_settings):
                    return await client.post(
                        "/api/ocr/extract",
                        files={"file": ("doc.png", img_bytes, "image/png")},
                        data={"source_language": "en"},
                    )
        finally:
            sem.release()

    res_busy = asyncio.run(run_busy_concurrency())
    assert res_busy.status_code == 503
    assert res_busy.headers.get("retry-after") == "5"


def test_full_app_multipart_streaming_and_misleading_content_length_return_413_then_recovers():
    async def streaming_chunks():
        boundary = b"----IndicLensTestBoundary"
        yield (
            b"--"
            + boundary
            + b'\r\nContent-Disposition: form-data; name="source_language"\r\n\r\nen\r\n--'
            + boundary
            + b'\r\nContent-Disposition: form-data; name="file"; filename="stream.png"\r\nContent-Type: image/png\r\n\r\n'
            + b"\x89PNG\r\n\x1a\n"
        )
        chunk = b"A" * (512 * 1024)
        for _ in range(22):  # 11 MB > 10 MB + 256 KB
            yield chunk
        yield b"\r\n--" + boundary + b"--\r\n"

    async def run_streaming_and_recovery():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res_stream = await client.post(
                "/api/ocr/extract",
                content=streaming_chunks(),
                headers={"Content-Type": "multipart/form-data; boundary=----IndicLensTestBoundary"},
            )
            assert res_stream.status_code == 413

            # Verify valid request still succeeds immediately after 413
            valid_res = await client.post(
                "/api/ocr/extract",
                files={"file": ("doc.png", _make_image_bytes("PNG"), "image/png")},
                data={"source_language": "en"},
            )
            assert valid_res.status_code in (200, 503)

    asyncio.run(run_streaming_and_recovery())

    # Misleading small Content-Length header in ASGI scope with valid multipart prefix and oversized streamed body
    async def run_misleading_content_length():
        sent: list[dict[str, Any]] = []
        boundary = b"----x"
        prefix = (
            b"--"
            + boundary
            + b'\r\nContent-Disposition: form-data; name="source_language"\r\n\r\nen\r\n--'
            + boundary
            + b'\r\nContent-Disposition: form-data; name="file"; filename="stream.png"\r\nContent-Type: image/png\r\n\r\n'
            + b"\x89PNG\r\n\x1a\n"
        )
        body_chunks = [prefix] + [b"B" * (1024 * 1024) for _ in range(11)]  # > 10 MB + 256 KB
        messages = [
            {"type": "http.request", "body": c, "more_body": i < len(body_chunks) - 1}
            for i, c in enumerate(body_chunks)
        ]

        async def receive():
            return messages.pop(0) if messages else {"type": "http.disconnect"}

        async def send(msg):
            sent.append(msg)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/ocr/extract",
            "raw_path": b"/api/ocr/extract",
            "query_string": b"",
            "headers": [
                (b"host", b"test"),
                (b"content-type", b"multipart/form-data; boundary=----x"),
                (b"content-length", b"128"),
            ],
            "client": ("127.0.0.1", 50000),
            "server": ("test", 80),
        }
        await app(scope, receive, send)
        return sent

    sent_misleading = asyncio.run(run_misleading_content_length())
    assert sent_misleading[0]["status"] == 413


def test_rate_limiter_strict_bucket_cap_and_eviction_boundary():
    from app.core.security import SlidingWindowRateLimiter

    capped = SlidingWindowRateLimiter(max_buckets=5)
    for idx in range(10):
        allowed, _, _ = capped.check(f"198.51.100.{idx}", "ocr", limit=2, window_seconds=60, now=100.0)
        assert allowed is True
        assert len(capped._buckets) <= 5

    # Regression check for call #256 boundary (new bucket must NOT be evicted on creation)
    limiter = SlidingWindowRateLimiter(max_buckets=4096)
    for idx in range(255):
        allowed, _, _ = limiter.check(f"192.0.2.{idx % 200}", "general", limit=10, window_seconds=60, now=200.0)
        assert allowed is True
    allowed_first, _, _ = limiter.check("203.0.113.250", "ocr", limit=1, window_seconds=60, now=200.0)
    allowed_second, _, _ = limiter.check("203.0.113.250", "ocr", limit=1, window_seconds=60, now=201.0)
    assert allowed_first is True
    assert allowed_second is False


def test_ocr_cancellation_does_not_release_semaphore_prematurely():
    import threading
    from app.models import OCRResponse

    started_evt = threading.Event()
    release_evt = threading.Event()
    concurrency_settings = Settings(OCR_MAX_CONCURRENCY=1, OCR_QUEUE_TIMEOUT_SECONDS=0.1)

    def blocking_ocr(**kwargs):
        started_evt.set()
        release_evt.wait(timeout=5.0)
        return OCRResponse(
            status="success",
            extracted_text="ok",
            raw_extracted_text="ok",
            normalization_applied=False,
            provider="Tesseract OCR (Local)",
            mode="local",
            source_language="en",
            language_name="English",
            tesseract_lang="eng",
            character_count=2,
            image_width=100,
            image_height=100,
        )

    img_bytes = _make_image_bytes("PNG")

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with (
                patch("app.api.ocr.get_settings", return_value=concurrency_settings),
                patch("app.api.ocr.extract_text_local", side_effect=blocking_ocr),
            ):
                task1 = asyncio.create_task(
                    client.post(
                        "/api/ocr/extract",
                        files={"file": ("doc1.png", img_bytes, "image/png")},
                        data={"source_language": "en"},
                    )
                )
                while not started_evt.is_set():
                    await asyncio.sleep(0.01)

                # Cancel client request while worker thread is still blocked
                task1.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task1

                # Slot MUST still be occupied while worker thread runs
                res_while_busy = await client.post(
                    "/api/ocr/extract",
                    files={"file": ("doc2.png", img_bytes, "image/png")},
                    data={"source_language": "en"},
                )
                assert res_while_busy.status_code == 503

                # Let worker thread complete and verify slot releases cleanly
                release_evt.set()
                await asyncio.sleep(0.05)
                res_after_release = await client.post(
                    "/api/ocr/extract",
                    files={"file": ("doc3.png", img_bytes, "image/png")},
                    data={"source_language": "en"},
                )
                assert res_after_release.status_code == 200

    asyncio.run(scenario())


def test_production_settings_fail_fast_on_unsafe_cors_or_proxy_trust():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(APP_ENV="production", CORS_ORIGINS="*")

    with pytest.raises(ValidationError):
        Settings(APP_ENV="production", TRUST_PROXY_HEADERS=True, TRUSTED_PROXY_IPS="")

    with pytest.raises(ValidationError):
        Settings(APP_ENV="production", TRUST_PROXY_HEADERS=True, TRUSTED_PROXY_IPS="0.0.0.0/0")

    safe_prod = Settings(
        APP_ENV="production",
        CORS_ORIGINS="https://indiclens.example",
        TRUST_PROXY_HEADERS=True,
        TRUSTED_PROXY_IPS="172.18.0.10",
    )
    assert safe_prod.api_docs_enabled is False
