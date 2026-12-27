# IndicLens Architecture & BHASHINI Integration Guide

## 1. System Overview

IndicLens separates local document OCR from cloud translation so each capability can operate independently and report its true status:

1. **Frontend (`frontend/`)**: Next.js (App Router) + TypeScript + Tailwind CSS. Communicates exclusively with the FastAPI backend via `frontend/src/lib/api.ts`. No API secrets ever enter client bundles.
2. **Backend (`backend/`)**: FastAPI + Pydantic v2. Validates uploaded images in memory, runs local Tesseract OCR via `pytesseract` + Pillow, and dispatches translation requests to either `MockTranslationProvider` (`BHASHINI_MODE=mock`) or `BhashiniTranslationProvider` (`BHASHINI_MODE=live`).

## 2. Local OCR Pipeline (`backend/app/services/ocr_service.py`)

- Reads uploaded files in bounded 64 KB chunks (`read_upload_bounded` in `backend/app/api/ocr.py`), aborting with HTTP `413` as soon as `MAX_UPLOAD_SIZE_MB` (default `10 MB`) is exceeded. Note: this bounds application-route memory reads after Starlette's multipart parser yields `UploadFile`; reverse-proxy (`client_max_body_size`) and ASGI server request-size limits should still be configured in deployment to reject oversized HTTP bodies before multipart parsing.
- Validates filename extension (`.jpg`, `.jpeg`, `.png`), MIME type, image dimensions (`MAX_IMAGE_DIMENSION`, default `10,000` px), pixel count (`MAX_IMAGE_PIXELS`, default `25,000,000` px, plus Pillow `DecompressionBombError` handling), and actual image binary header using Pillow `Image.verify()`.
- Never persists uploaded images to disk.
- Normalizes EXIF orientation, flattens alpha channels onto white, converts to grayscale, applies autocontrast and contrast enhancement, and upscales small images before calling Tesseract.
- Detects whether `tesseract` is installed and queries `tesseract --list-langs` so only genuinely installed language packs are advertised as locally available.
- Applies safe Unicode normalization (`normalize_ocr_text`: NFC composition, removal of spurious `U+200B`/`U+FEFF` and word-boundary `U+200C` artifacts) while returning `raw_extracted_text` alongside `extracted_text` for debugging.

## 3. BHASHINI Dhruva Integration (`backend/app/integrations/bhashini/`)

- `client.py` implements the official Dhruva pipeline endpoint (`POST https://dhruva-api.bhashini.gov.in/services/inference/pipeline`) for both `ocr` and `translation` `pipelineTasks`.
- `provider.py` validates credentials (`BHASHINI_INFERENCE_API_KEY`) and configured `serviceId` values (`BHASHINI_TRANSLATION_SERVICE_ID`, `BHASHINI_OCR_SERVICE_ID`) without inventing model IDs.
- **Operational vs. adapter capability**: While the BHASHINI OCR adapter (`run_ocr` / `extract_ocr`) is implemented in code, `/api/ocr/extract` currently routes exclusively to local Tesseract OCR; `/api/languages` and `/api/integrations/bhashini/status` truthfully report `ocr_live_operational=False` and `bhashini_live_ocr_configured=False` until BHASHINI OCR routing is enabled.
- **Same-language guard**: `translate_text` rejects requests where `source_language == target_language` with HTTP `400` rather than forwarding redundant translation calls or returning unchanged text as a translation.
- **No silent fallback**: when `BHASHINI_MODE=live`, failures or missing credentials return explicit HTTP errors rather than falling back to mock output.
- **Explicit mock mode**: when `BHASHINI_MODE=mock`, `MockTranslationProvider` prefixes output with `[DEMO / SIMULATED — NOT LIVE BHASHINI TRANSLATION]` and returns `is_simulated: true`.
