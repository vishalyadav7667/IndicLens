# IndicLens Architecture & BHASHINI Integration Guide

## 1. System Overview

IndicLens separates local document OCR from cloud translation so each capability can operate independently and report its true status:

1. **Frontend (`frontend/`)**: Next.js (App Router) + TypeScript + Tailwind CSS. Communicates exclusively with the FastAPI backend via `frontend/src/lib/api.ts`. No API secrets ever enter client bundles.
2. **Backend (`backend/`)**: FastAPI + Pydantic v2. Validates uploaded images in memory, runs local Tesseract OCR via `pytesseract` + Pillow, and dispatches translation requests to either `MockTranslationProvider` (`BHASHINI_MODE=mock`) or `BhashiniTranslationProvider` (`BHASHINI_MODE=live`).

## 2. Local OCR Pipeline (`backend/app/services/ocr_service.py`)

- Validates file size (<= 10 MB), filename extension (`.jpg`, `.jpeg`, `.png`), MIME type, and actual image binary header using Pillow `Image.verify()`.
- Never persists uploaded images to disk.
- Normalizes EXIF orientation, flattens alpha channels onto white, converts to grayscale, applies autocontrast and contrast enhancement, and upscales small images before calling Tesseract.
- Detects whether `tesseract` is installed and queries `tesseract --list-langs` so only genuinely installed language packs are advertised as locally available.
- Applies safe Unicode normalization (`normalize_ocr_text`: NFC composition, removal of spurious `U+200B`/`U+FEFF` and word-boundary `U+200C` artifacts) while returning `raw_extracted_text` alongside `extracted_text` for debugging.

## 3. BHASHINI Dhruva Integration (`backend/app/integrations/bhashini/`)

- `client.py` implements the official Dhruva pipeline endpoint (`POST https://dhruva-api.bhashini.gov.in/services/inference/pipeline`) for both `ocr` and `translation` `pipelineTasks`.
- `provider.py` validates credentials (`BHASHINI_INFERENCE_API_KEY`) and configured `serviceId` values (`BHASHINI_TRANSLATION_SERVICE_ID`, `BHASHINI_OCR_SERVICE_ID`) without inventing model IDs.
- **No silent fallback**: when `BHASHINI_MODE=live`, failures or missing credentials return explicit HTTP errors rather than falling back to mock output.
- **Explicit mock mode**: when `BHASHINI_MODE=mock`, `MockTranslationProvider` prefixes output with `[DEMO / SIMULATED — NOT LIVE BHASHINI TRANSLATION]` and returns `is_simulated: true`.
