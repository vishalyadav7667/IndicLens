"""Translation, languages, and BHASHINI integration status endpoints."""

from fastapi import APIRouter, HTTPException

from app.core.config import get_settings
from app.core.languages import SUPPORTED_LANGUAGE_CATALOG
from app.integrations.bhashini.client import BhashiniClientError
from app.integrations.bhashini.provider import BHASHINI_OCR_LANGUAGES_BY_MODALITY, BhashiniProvider
from app.models import (
    BhashiniStatusResponse,
    LanguageCapability,
    LanguagesResponse,
    TranslationRequest,
    TranslationResponse,
)
from app.services.ocr_service import get_tesseract_runtime_status
from app.services.translation_service import TranslationError, translate_text

router = APIRouter(prefix="/api", tags=["Translation & Integrations"])


@router.post("/translate", response_model=TranslationResponse)
async def translate_document_text(payload: TranslationRequest) -> TranslationResponse:
    """Translate extracted text using live BHASHINI or explicit mock mode."""
    settings = get_settings()
    try:
        return await translate_text(
            text=payload.text,
            source_language=payload.source_language,
            target_language=payload.target_language,
            settings=settings,
        )
    except TranslationError as exc:
        detail_payload = {"message": exc.message}
        if exc.detail:
            detail_payload["detail"] = exc.detail
        raise HTTPException(status_code=exc.status_code, detail=detail_payload) from exc
    except BhashiniClientError as exc:
        detail_payload = {"message": exc.message}
        if exc.detail:
            detail_payload["detail"] = exc.detail
        raise HTTPException(status_code=exc.status_code, detail=detail_payload) from exc


@router.get("/languages", response_model=LanguagesResponse)
async def list_languages() -> LanguagesResponse:
    """Return language options with honest local OCR vs BHASHINI live capability flags."""
    settings = get_settings()
    runtime = get_tesseract_runtime_status(settings)
    bhashini_status = BhashiniProvider(settings).get_status()
    installed_set = set(runtime.installed_tesseract_langs)

    bhashini_ocr_langs = BHASHINI_OCR_LANGUAGES_BY_MODALITY[settings.bhashini_ocr_modality]

    capabilities = [
        LanguageCapability(
            code=lang.code,
            name=lang.name,
            native_name=lang.native_name,
            tesseract_code=lang.tesseract_code,
            local_ocr_installed=(lang.tesseract_code in installed_set),
            bhashini_live_ocr_configured=(
                bhashini_status.ocr_live_configured and lang.code in bhashini_ocr_langs
            ),
            bhashini_live_ocr_operational=False,
            bhashini_live_translation_configured=bhashini_status.live_ready,
            demo_translation_available=(settings.effective_translation_provider == "mock"),
        )
        for lang in SUPPORTED_LANGUAGE_CATALOG
    ]

    if not runtime.tesseract_installed:
        note = (
            "Tesseract OCR is not installed locally, so local OCR languages are unavailable. "
            "Install Tesseract OCR to enable local extraction."
        )
    elif not bhashini_status.live_ready:
        note = (
            f"Local OCR is available for {len(installed_set)} installed Tesseract pack(s). "
            "Live BHASHINI translation is not configured yet; translation runs in explicit demo/mock mode."
        )
    else:
        note = (
            f"Local OCR is available for {len(installed_set)} installed Tesseract pack(s) "
            "and BHASHINI live translation is configured."
        )

    return LanguagesResponse(
        languages=capabilities,
        local_ocr=runtime,
        bhashini_mode=settings.bhashini_mode,
        bhashini_live_ready=bhashini_status.live_ready,
        bhashini_ocr_live_operational=False,
        capability_note=note,
    )


@router.get("/integrations/bhashini/status", response_model=BhashiniStatusResponse)
async def get_bhashini_integration_status() -> BhashiniStatusResponse:
    """Return non-secret configuration and readiness status for BHASHINI."""
    settings = get_settings()
    return BhashiniProvider(settings).get_status()
