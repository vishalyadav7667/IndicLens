"""OCR API endpoints."""

import asyncio
import functools
from typing import Tuple
from weakref import WeakKeyDictionary

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.core.config import get_settings
from app.core.languages import LANGUAGE_BY_CODE
from app.integrations.bhashini.client import BhashiniClientError
from app.integrations.bhashini.provider import BhashiniProvider
from app.models import OCRResponse
from app.services.ocr_service import (
    OCRError,
    extract_text_local,
    normalize_ocr_text,
    validate_and_load_image,
)

router = APIRouter(prefix="/api/ocr", tags=["OCR"])

UPLOAD_READ_CHUNK_BYTES = 64 * 1024  # 64 KB
_OCR_SEMAPHORES: WeakKeyDictionary[asyncio.AbstractEventLoop, Tuple[int, asyncio.Semaphore]] = (
    WeakKeyDictionary()
)


def _get_ocr_semaphore(max_concurrency: int) -> asyncio.Semaphore:
    """Return a per-event-loop semaphore enforcing OCR worker concurrency."""
    loop = asyncio.get_running_loop()
    entry = _OCR_SEMAPHORES.get(loop)
    if entry is None or entry[0] != max_concurrency:
        semaphore = asyncio.Semaphore(max_concurrency)
        _OCR_SEMAPHORES[loop] = (max_concurrency, semaphore)
        return semaphore
    return entry[1]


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
    semaphore = _get_ocr_semaphore(settings.ocr_max_concurrency)
    acquired = False
    slot_handed_off = False

    try:
        file_bytes = await read_upload_bounded(file, settings.max_upload_size_bytes)
        await file.close()

        if settings.ocr_provider == "bhashini":
            lang_code = source_language.strip().lower()
            lang_meta = LANGUAGE_BY_CODE.get(lang_code)
            if not lang_meta:
                raise OCRError(
                    f"Unsupported source language code '{source_language}'.",
                    status_code=400,
                )
            validated = validate_and_load_image(
                file_bytes=file_bytes,
                filename=file.filename,
                content_type=file.content_type,
                max_size_bytes=settings.max_upload_size_bytes,
                max_image_pixels=settings.max_image_pixels,
                max_image_dimension=settings.max_image_dimension,
            )
            width, height = validated.width, validated.height
            validated.image.close()

            try:
                await asyncio.wait_for(
                    semaphore.acquire(),
                    timeout=settings.ocr_queue_timeout_seconds,
                )
                acquired = True
            except asyncio.TimeoutError as exc:
                raise HTTPException(
                    status_code=503,
                    detail={
                        "message": "OCR processing capacity is currently busy. Please retry shortly.",
                        "detail": "Maximum concurrent OCR jobs reached.",
                    },
                    headers={"Retry-After": "5"},
                ) from exc

            raw_text = await BhashiniProvider(settings).extract_ocr(
                image_bytes=file_bytes,
                source_language=lang_code,
            )
            raw_extracted_text = raw_text.strip()
            extracted_text = normalize_ocr_text(raw_extracted_text, language_code=lang_code)
            warning = (
                f"BHASHINI OCR completed, but no readable text was detected for {lang_meta.name}."
                if not extracted_text
                else None
            )
            return OCRResponse(
                status="success",
                extracted_text=extracted_text,
                raw_extracted_text=raw_extracted_text,
                normalization_applied=(extracted_text != raw_extracted_text),
                provider="BHASHINI Dhruva API (Live)",
                mode="live",
                source_language=lang_meta.code,
                language_name=lang_meta.name,
                tesseract_lang=None,
                character_count=len(extracted_text),
                image_width=width,
                image_height=height,
                warning=warning,
            )

        try:
            await asyncio.wait_for(
                semaphore.acquire(),
                timeout=settings.ocr_queue_timeout_seconds,
            )
            acquired = True
        except asyncio.TimeoutError as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "OCR processing capacity is currently busy. Please retry shortly.",
                    "detail": "Maximum concurrent OCR jobs reached.",
                },
                headers={"Retry-After": "5"},
            ) from exc

        loop = asyncio.get_running_loop()
        executor_future = loop.run_in_executor(
            None,
            functools.partial(
                extract_text_local,
                file_bytes=file_bytes,
                filename=file.filename,
                content_type=file.content_type,
                source_language=source_language,
                settings=settings,
            ),
        )

        # Keep semaphore slot held until the background worker thread actually finishes,
        # even if the HTTP client disconnects or cancels the awaiting coroutine.
        def _on_ocr_done(fut: asyncio.Future[OCRResponse]) -> None:
            if not fut.cancelled():
                _ = fut.exception()
            semaphore.release()

        executor_future.add_done_callback(_on_ocr_done)
        slot_handed_off = True
        return await asyncio.shield(executor_future)
    except OCRError as exc:
        detail_payload = {"message": exc.message}
        if exc.detail:
            detail_payload["detail"] = exc.detail
        raise HTTPException(status_code=exc.status_code, detail=detail_payload) from exc
    except BhashiniClientError as exc:
        detail_payload = {"message": exc.message}
        if exc.detail:
            detail_payload["detail"] = exc.detail
        raise HTTPException(status_code=exc.status_code, detail=detail_payload) from exc
    finally:
        if acquired and not slot_handed_off:
            semaphore.release()
        await file.close()
