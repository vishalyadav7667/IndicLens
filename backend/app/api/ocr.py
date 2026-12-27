"""OCR API endpoints."""

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.core.config import get_settings
from app.models import OCRResponse
from app.services.ocr_service import OCRError, extract_text_local

router = APIRouter(prefix="/api/ocr", tags=["OCR"])

UPLOAD_READ_CHUNK_BYTES = 64 * 1024  # 64 KB


async def read_upload_bounded(
    file: UploadFile,
    max_size_bytes: int,
    chunk_size: int = UPLOAD_READ_CHUNK_BYTES,
) -> bytes:
    """Read an UploadFile in chunks and abort as soon as max_size_bytes is exceeded."""
    max_mb = max_size_bytes // (1024 * 1024)
    if file.size is not None and file.size > max_size_bytes:
        raise OCRError(
            f"File exceeds the maximum allowed size of {max_mb} MB.",
            status_code=413,
        )

    buffer = bytearray()
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        if len(buffer) + len(chunk) > max_size_bytes:
            raise OCRError(
                f"File exceeds the maximum allowed size of {max_mb} MB.",
                status_code=413,
            )
        buffer.extend(chunk)

    return bytes(buffer)


@router.post("/extract", response_model=OCRResponse)
async def extract_ocr_text(
    file: UploadFile = File(..., description="Image file (JPG, JPEG, or PNG, max 10 MB)"),
    source_language: str = Form(default="en", description="ISO 639-1 language code"),
) -> OCRResponse:
    """Extract text from an uploaded image using local Tesseract OCR."""
    settings = get_settings()

    try:
        file_bytes = await read_upload_bounded(file, settings.max_upload_size_bytes)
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
