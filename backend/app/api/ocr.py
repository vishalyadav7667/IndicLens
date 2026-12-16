"""OCR API endpoints."""

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.core.config import get_settings
from app.models import OCRResponse
from app.services.ocr_service import OCRError, extract_text_local

router = APIRouter(prefix="/api/ocr", tags=["OCR"])


@router.post("/extract", response_model=OCRResponse)
async def extract_ocr_text(
    file: UploadFile = File(..., description="Image file (JPG, JPEG, or PNG, max 10 MB)"),
    source_language: str = Form(default="en", description="ISO 639-1 language code"),
) -> OCRResponse:
    """Extract text from an uploaded image using local Tesseract OCR."""
    settings = get_settings()

    try:
        file_bytes = await file.read()
        return extract_text_local(
            file_bytes=file_bytes,
            filename=file.filename,
            content_type=file.content_type,
            source_language=source_language,
            settings=settings,
        )
    except OCRError as exc:
        detail_payload = {"message": exc.message}
        if exc.detail:
            detail_payload["detail"] = exc.detail
        raise HTTPException(status_code=exc.status_code, detail=detail_payload) from exc
    finally:
        await file.close()
