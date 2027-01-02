# IndicLens Architecture & BHASHINI Integration Guide

## 1. System Overview

IndicLens separates local document OCR from cloud translation so each capability can operate independently and report its true status:

1. **Frontend (`frontend/`)**: Next.js (App Router) + TypeScript + Tailwind CSS. Communicates exclusively with the FastAPI backend via `frontend/src/lib/api.ts`. No API secrets ever enter client bundles.
2. **Backend (`backend/`)**: FastAPI + Pydantic v2. Validates uploaded images in memory, runs local Tesseract OCR via `pytesseract` + Pillow, and dispatches translation requests to either `MockTranslationProvider` (`BHASHINI_MODE=mock`) or `BhashiniTranslationProvider` (`BHASHINI_MODE=live`).

## 2. Local OCR & Security Pipeline (`backend/app/`)

- **Request-Size & Rate-Limit Middleware (`backend/app/core/security.py`)**: Pure ASGI middleware (`RequestSizeLimitMiddleware`) validates `Content-Length` and streams request chunks incrementally to reject oversized payloads with HTTP `413` before FastAPI/Starlette multipart buffering completes (`10 MB + 256 KB` envelope for `/api/ocr/extract`, `256 KB` for JSON endpoints). `RateLimitMiddleware` applies configurable sliding-window rate limits (HTTP `429` + `Retry-After`) using peer socket IPs unless `TRUST_PROXY_HEADERS=true` and the peer matches `TRUSTED_PROXY_IPS` (exact IP or CIDR). `SecurityHeadersMiddleware` applies `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, and `Cache-Control: no-store` on `/api/*`.
- **Bounded Upload & Worker Controls (`backend/app/api/ocr.py` & `backend/app/services/ocr_service.py`)**: Reads `UploadFile` in 64 KB chunks up to `MAX_UPLOAD_SIZE_MB` (default `10 MB`), runs Tesseract in worker threads bounded by an `asyncio.Semaphore` (`OCR_MAX_CONCURRENCY`, default `4`, returning HTTP `503` + `Retry-After` if queue wait exceeds `OCR_QUEUE_TIMEOUT_SECONDS`), and enforces `OCR_TIMEOUT_SECONDS` (default `30s`, returning HTTP `504`).
- Validates filename extension (`.jpg`, `.jpeg`, `.png`), MIME type, image dimensions (`MAX_IMAGE_DIMENSION`, default `10,000` px), pixel count (`MAX_IMAGE_PIXELS`, default `25,000,000` px, plus Pillow `DecompressionBombError` handling), and actual image binary header using Pillow `Image.verify()`.
- Never persists uploaded images to disk or logs document contents/API keys.
- Normalizes EXIF orientation, flattens alpha channels onto white, converts to grayscale, applies autocontrast and contrast enhancement, and upscales small images (`2x` when both dimensions `< 1000` px; `1.5x` for wide short-height banners with `min(width, height) < 500` px and `max(width, height) < 2500` px) before calling Tesseract.
- Detects whether `tesseract` is installed and queries `tesseract --list-langs` so only genuinely installed language packs are advertised as locally available.
- Applies safe Unicode normalization (`normalize_ocr_text`: NFC composition, removal of spurious `U+200B`/`U+FEFF` and word-boundary `U+200C` artifacts) while returning `raw_extracted_text` alongside `extracted_text` for debugging.

## 3. Frontend Same-Origin API Proxy (`frontend/src/app/api/[...path]/route.ts`)

- When `NEXT_PUBLIC_API_BASE_URL` is unset/empty (the production and Docker default), `frontend/src/lib/api.ts` calls same-origin `/api/*` endpoints instead of `127.0.0.1:8000`.
- The Next.js Route Handler forwards only allowlisted paths (`health`, `languages`, `ocr/extract`, `translate`, `integrations/bhashini/status`) at runtime to server-side `BACKEND_INTERNAL_URL` with bounded body streaming (`MAX_PROXY_BODY_BYTES`), keeping internal service addresses and server environment variables out of browser bundles.

## 4. BHASHINI Dhruva Integration (`backend/app/integrations/bhashini/`)

- `client.py` implements the official Dhruva pipeline endpoint (`POST https://dhruva-api.bhashini.gov.in/services/inference/pipeline`) for both `ocr` and `translation` `pipelineTasks`.
- `provider.py` validates credentials (`BHASHINI_INFERENCE_API_KEY`) and configured `serviceId` values (`BHASHINI_TRANSLATION_SERVICE_ID`, `BHASHINI_OCR_SERVICE_ID`) without inventing model IDs.
- **Operational vs. adapter capability**: While the BHASHINI OCR adapter (`run_ocr` / `extract_ocr`) is implemented in code, `/api/ocr/extract` currently routes exclusively to local Tesseract OCR; `/api/languages` and `/api/integrations/bhashini/status` truthfully report `ocr_live_operational=False` and `bhashini_live_ocr_configured=False` until BHASHINI OCR routing is enabled.
- **Same-language guard**: `translate_text` rejects requests where `source_language == target_language` with HTTP `400` rather than forwarding redundant translation calls or returning unchanged text as a translation.
- **No silent fallback**: when `BHASHINI_MODE=live`, failures or missing credentials return explicit HTTP errors rather than falling back to mock output.
- **Explicit mock mode**: when `BHASHINI_MODE=mock`, `MockTranslationProvider` prefixes output with `[DEMO / SIMULATED — NOT LIVE BHASHINI TRANSLATION]` and returns `is_simulated: true`.
