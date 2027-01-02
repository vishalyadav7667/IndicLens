# IndicLens — Multilingual Document OCR & Translator

IndicLens is a full-stack Indian-language document accessibility application combining local **Tesseract OCR** (`pytesseract` + Pillow) with a **BHASHINI Dhruva** integration layer.

> [!NOTE]
> **Integration Status:** Translation currently runs in explicit **demo / simulated mode (`BHASHINI_MODE=mock`)** because live BHASHINI developer access and API credentials are pending approval. Simulated outputs are visibly labeled `DEMO / SIMULATED` and are never presented as live BHASHINI translations.

---

## Key Features

- **Document Image Upload & Preview**: Drag-and-drop or browse `JPG`, `JPEG`, and `PNG` images up to 10 MB with client- and server-side format, MIME, and binary header validation.
- **Local OCR (`pytesseract` + Pillow)**: In-memory image preprocessing (EXIF orientation normalization, alpha flattening, grayscale conversion, autocontrast, and small-image upscaling) with zero permanent file storage.
- **Safe Unicode Normalization**: Canonicalizes combining sequences (NFC), removes always-spurious zero-width artifacts (`U+200B`, `U+FEFF`), and strips trailing word-boundary `U+200C` (ZWNJ) artifacts emitted by Tesseract's Tamil model while preserving raw OCR output (`raw_extracted_text`) for inspection.
- **Honest Capability Detection**: Dynamically detects whether Tesseract is installed and queries installed language packs (`tesseract --list-langs`), rather than claiming unavailable languages are supported.
- **Editable Extracted Text**: Review and correct extracted text before translation with live character count, copy support, and a raw-OCR comparison toggle when normalization is applied.
- **BHASHINI Dhruva Adapter**: Implements official BHASHINI Dhruva pipeline schemas (`ocr` and `translation`) with strict separation between `mock` and `live` modes and no silent fallback to mock on live errors.
- **Export**: Copy translated text or download it as a `.txt` file (`indiclens-translation-<lang>.txt`).

---

## Technology Stack

- **Frontend**: Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS v4, `lucide-react`
- **Backend**: Python 3.11+ (verified on 3.14), FastAPI, Pydantic v2, `pydantic-settings`, `httpx`, Pillow, `pytesseract`
- **Local OCR Engine**: Tesseract OCR (verified on v5.5.3 on Windows)
- **Cloud Language Integration**: BHASHINI Dhruva Inference Pipeline API (`https://dhruva-api.bhashini.gov.in/services/inference/pipeline`)

---

## Architecture

IndicLens separates local document OCR from cloud translation across two decoupled services:

1. **Next.js Frontend (`frontend/`)**: Provides the single-workspace UI and communicates with the FastAPI backend via `frontend/src/lib/api.ts`. In production and Docker builds, requests default to same-origin `/api/*` routed through the Next.js server proxy (`src/app/api/[...path]/route.ts`) to `BACKEND_INTERNAL_URL`. No API keys or credentials exist in client code.
2. **FastAPI Backend (`backend/`)**:
   - `app/core/security.py`: Pure ASGI middleware enforcing pre-multipart request-size limits (`413`), configurable sliding-window rate limits (`429` + `Retry-After`), trusted proxy IP/CIDR resolution, and HTTP security headers.
   - `app/services/ocr_service.py`: Validates uploaded images in memory, checks Tesseract runtime availability and installed packs, preprocesses images with Pillow, executes bounded-concurrency/timeout local OCR, and applies safe Unicode normalization while preserving `raw_extracted_text`.
   - `app/integrations/bhashini/`: Implements the async Dhruva HTTP client (`client.py`) and configuration validator (`provider.py`) without hardcoding unverified model `serviceId` values.
   - `app/services/translation_service.py`: Dispatches strictly to `MockTranslationProvider` (`BHASHINI_MODE=mock`) or `BhashiniTranslationProvider` (`BHASHINI_MODE=live`).

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for pipeline, security, CI, and container deployment details.

---

## Project Structure

```text
IndicLens/
  .github/
    workflows/
      ci.yml
      docker-smoke.yml
  backend/
    app/
      api/
        ocr.py
        translation.py
      core/
        config.py
        languages.py
        security.py
      integrations/
        bhashini/
          client.py
          discovery.py
          provider.py
          security.py
      services/
        ocr_service.py
        translation_service.py
      main.py
      models.py
    tests/
      test_api.py
      test_bhashini_integration.py
    .dockerignore
    .env.example
    Dockerfile
    requirements.lock
    requirements.txt
  deploy/
    nginx.conf
  docs/
    screenshots/
      desktop-workspace.png
      hindi-ocr.png
      mobile-workspace.png
      mock-translation.png
      tamil-ocr.png
    ARCHITECTURE.md
    BHASHINI_INTEGRATION.md
    DEPLOYMENT.md
  frontend/
    src/
      app/
        api/
          [...path]/
            route.ts
        globals.css
        layout.tsx
        page.tsx
      components/
        ui/
          badge.tsx
          button.tsx
          card.tsx
          textarea.tsx
        Header.tsx
        ImagePreview.tsx
        LanguageSelector.tsx
        OCRResult.tsx
        TranslationPanel.tsx
        UploadPanel.tsx
        WorkflowSteps.tsx
      lib/
        api.ts
        utils.ts
      types/
        index.ts
    .dockerignore
    .env.example
    Dockerfile
    package.json
  sample_images/
    sample_clinic_slip_en.jpg
    sample_notice_en.png
    sample_notice_hi.png
    sample_notice_ta.png
  scripts/
    browser_regression.mjs
  .gitignore
  compose.yaml
  LICENSE
  README.md
```

---

## Prerequisites

- **Python 3.11+**
- **Node.js 20+** and `npm`
- **Tesseract OCR** (required for local text extraction)

---

## Windows Installation & Setup

### 1. Install Tesseract OCR and Language Packs (Windows)

1. Install Tesseract OCR via `winget` or the UB-Mannheim installer:
   ```powershell
   winget install --id UB-Mannheim.TesseractOCR
   ```
   Or download from <https://github.com/UB-Mannheim/tesseract/wiki>.
2. During setup, select the Indian-script language packs you need (for example Hindi `hin` and Tamil `tam`), **or** download `<lang>.traineddata` files from <https://github.com/tesseract-ocr/tessdata_fast> and copy them to:
   ```text
   C:\Program Files\Tesseract-OCR\tessdata\
   ```
3. Ensure `C:\Program Files\Tesseract-OCR` is on your system `PATH`, or set `TESSERACT_CMD` in `backend/.env`:
   ```env
   TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
   ```
4. Verify your installation:
   ```powershell
   "C:\Program Files\Tesseract-OCR\tesseract.exe" --version
   "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
   ```

### 2. Backend Setup (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload --port 8000
```

- API base URL: `http://127.0.0.1:8000`
- OpenAPI docs: `http://127.0.0.1:8000/docs`

### 3. Frontend Setup (Next.js)

```powershell
cd frontend
copy .env.example .env.local
npm install
npm run dev
```

- Web UI: `http://localhost:3000`
- For a production build locally: `npm run build` followed by `npm run start -- -p 3000 -H 127.0.0.1`

---

## Enabling Live BHASHINI Integration (When Approved)

By default, `backend/.env.example` sets `BHASHINI_MODE=mock`, `TRANSLATION_PROVIDER=auto`, and `OCR_PROVIDER=local`. Live BHASHINI translation is pending developer access approval (support ticket `BHASHINI-TID-0967`). Once credentials are issued from the [BHASHINI Developer Portal](https://bhashini-developer-portal.bhashini.co.in/docs/get-started):

1. Update `backend/.env` (never commit `.env`):
   ```env
   BHASHINI_MODE=live
   # Option A: Static Dhruva Inference credentials
   BHASHINI_INFERENCE_API_KEY=<your-inference-api-key>
   BHASHINI_TRANSLATION_SERVICE_ID=<your-translation-service-id>
   # Option B: Dynamic ULCA Pipeline Discovery
   BHASHINI_USER_ID=<your-user-id>
   BHASHINI_ULCA_API_KEY=<your-ulca-api-key>
   BHASHINI_PIPELINE_ID=<your-pipeline-id>
   # Optional if switching OCR from local Tesseract to BHASHINI OCR:
   # OCR_PROVIDER=bhashini
   # BHASHINI_OCR_SERVICE_ID=<your-ocr-service-id>
   ```
2. Restart the FastAPI backend.
3. Confirm readiness via `GET /api/integrations/bhashini/status` or the status badge in the IndicLens header, and follow [docs/BHASHINI_INTEGRATION.md](docs/BHASHINI_INTEGRATION.md) for the Phase 5B live verification checklist.

> [!NOTE]
> **CI & Verification Status**: Phase 4 CI (`IndicLens CI` run `53282025279`) and container smoke tests (`IndicLens Docker Smoke Test` run `53282025296`) passed on GitHub for commit `e20973e`. Phase 5A BHASHINI ULCA discovery, SSRF allowlist validation, bounded retries, and provider selection tests have been verified locally with mocked HTTP responses (`pytest`), and will run on GitHub Actions once Phase 5A is committed and pushed.

---

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Service health, Tesseract availability, and active BHASHINI mode |
| `GET` | `/api/languages` | Language catalog distinguishing installed local Tesseract packs from operational BHASHINI capabilities (`bhashini_ocr_live_operational: false`) |
| `GET` | `/api/integrations/bhashini/status` | Non-secret BHASHINI configuration, adapter implementation, and operational readiness flags |
| `POST` | `/api/ocr/extract` | Bounded-stream multipart upload (`file`, `source_language`; max `10 MB`, `25M` px / `10,000` px dim) returning `extracted_text`, `raw_extracted_text`, and `normalization_applied` |
| `POST` | `/api/translate` | JSON translation (`text`, `source_language`, `target_language`) via live BHASHINI or explicit mock mode; rejects `source_language == target_language` with HTTP `400` |

---

## Sample-Based OCR Test Results

Measured against `POST /api/ocr/extract` using Tesseract OCR `v5.5.3` (`eng`, `hin`, `tam`) on the clean synthetic notices in `sample_images/`. These are **sample-based results** on printed test images and are not general benchmarks for scanned or handwritten documents.

| Language | Sample Image | Raw Char Acc (Before → After Norm) | WS-Norm Char Acc (Before → After Norm) | Word Acc (Before → After Norm) | Notes |
| --- | --- | --- | --- | --- | --- |
| English (`en`) | `sample_images/sample_notice_en.png` | `100.00%` → `100.00%` | `100.00%` → `100.00%` | `100.00%` → `100.00%` (`0` edits) | Exact match (`CER 0.0000`, `WER 0.0000`) |
| Hindi (`hi`) | `sample_images/sample_notice_hi.png` | `100.00%` → `100.00%` | `100.00%` → `100.00%` | `100.00%` → `100.00%` (`0` edits) | Exact match (`CER 0.0000`, `WER 0.0000`) |
| Tamil (`ta`, baseline before 1.5x banner upscale) | `sample_images/sample_notice_ta.png` | `93.55%` → `97.42%` | `94.84%` → `98.71%` | `68.42%` (`6` edits) → `94.74%` (`1` edit) | Safe Unicode normalization removed 6 trailing `U+200C` (ZWNJ) artifacts; 1 misrecognition (`டிஜிட்டல்` → `மூஜிட்டல்`, `CER 0.0129`, `WER 0.0526`) |
| Tamil (`ta`, with 1.5x short-height banner upscale) | `sample_images/sample_notice_ta.png` | `94.84%` → `100.00%` | `96.13%` → `100.00%` | `68.42%` (`6` edits) → `100.00%` (`0` edits) | Measured on Windows Tesseract `v5.5.3` (`CER 0.0000`, `WER 0.0000`); Linux `tesseract-ocr` versions/traineddata can still differ by character substitutions |

---

## Screenshots

All screenshots below were captured using synthetic sample notices from `sample_images/` with local Tesseract OCR and explicit `DEMO / SIMULATED` translation mode.

### Desktop Workspace (`1280×800`)
Displays the IndicLens header, GitHub link, live capability badges, 5-step workflow strip (`Upload` → `Extract` → `Review` → `Translate` → `Export`), image preview, and OCR/Translation workspace.

![IndicLens Desktop Workspace](docs/screenshots/desktop-workspace.png)

### Mobile Workspace (`390×844`)
Responsive single-column mobile layout with wrapped status badges, step progression, and accessible touch controls with zero horizontal overflow.

![IndicLens Mobile Workspace](docs/screenshots/mobile-workspace.png)

### Hindi OCR Example (`sample_notice_hi.png`)
Devanagari text extracted via local Tesseract (`hin`), alongside the same-language translation guard when both source and target languages are set to Hindi.

![IndicLens Hindi OCR](docs/screenshots/hindi-ocr.png)

### Tamil OCR & Raw Output Toggle (`sample_notice_ta.png`)
Tamil text extracted via local Tesseract (`tam`) showing safe Unicode normalization (`156` normalized characters vs. `162` raw pre-normalization characters with trailing `U+200C` removed).

![IndicLens Tamil OCR](docs/screenshots/tamil-ocr.png)

### Simulated Translation Output (`DEMO / SIMULATED`)
Explicitly labeled mock translation output (`DEMO / SIMULATED` badge and `IndicLens Demo Simulator (Mock Mode)` provider attribution) before live BHASHINI credentials are configured.

![IndicLens Mock Translation](docs/screenshots/mock-translation.png)

---

## Testing & Verification

Run all automated backend tests (from `backend/`):

```powershell
.\.venv\Scripts\python.exe -m pytest tests -v
```

Run frontend lint, typecheck, and production build (from `frontend/`):

```powershell
npm run lint
npx tsc --noEmit
npm run build
```

Run reproducible headless browser & accessibility checks (requires pinned `playwright-core@1.66.1` and `axe-core@4.14.1` installed in a temporary folder so `frontend/package.json` stays minimal):

```powershell
npm --prefix "$env:TEMP\indic_e2e_tools" install --no-save playwright-core@1.66.1 axe-core@4.14.1
$env:NODE_PATH="$env:TEMP\indic_e2e_tools\node_modules"; node scripts/browser_regression.mjs
```

### Container Deployment (Docker Compose)

```bash
docker compose up --build -d
# Or with Nginx reverse proxy on port 8080:
docker compose --profile proxy up --build -d
```

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for full CI, container, API routing, rate limiting, dependency audit, and production security checklist details.

---

## Current Limitations

- **Simulated Translation Only**: `BHASHINI_MODE` defaults to `mock`; live translation cannot run until BHASHINI developer credentials and service IDs are configured.
- **BHASHINI OCR Not Routed Yet**: The BHASHINI OCR adapter (`BhashiniProvider.extract_ocr`) is implemented in code for future use, but `/api/ocr/extract` currently uses local Tesseract OCR only.
- **Request Limits & Process-Local Rate Limiting**: `RequestSizeLimitMiddleware` rejects oversized requests with HTTP `413` before multipart buffering, and `SlidingWindowRateLimiter` enforces configurable process-local rate limits (`429` + `Retry-After`). Multi-worker/multi-replica deployments still require edge/reverse-proxy body limits (`deploy/nginx.conf`) and shared rate limiting.
- **Unverified Container Runtime on Local Host**: Docker files (`compose.yaml`, `backend/Dockerfile`, `frontend/Dockerfile`) are provided and YAML-validated, but Docker Engine is not installed on the local verification host, so live container builds remain unverified locally.
- **No Authentication**: IndicLens is an unauthenticated MVP workspace; public-internet deployments should add TLS termination, edge rate limiting, and access controls if handling sensitive documents.
- **Local OCR Language Coverage**: Only languages whose `.traineddata` files are installed locally in Tesseract (`eng`, `hin`, `tam` in the verified environment) can run local OCR.
- **Tamil & Cross-Platform OCR Recognition Variance**: While safe Unicode normalization removes trailing `U+200C` artifacts and 1.5x short-height upscaling improves clean synthetic Tamil sample recognition on Windows Tesseract `v5.5.3`, character misrecognitions (e.g., `டிஜிட்டல்` → `மூஜிட்டல்` or differences across Linux `tesseract-ocr` versions/traineddata) can still occur and must be reviewed in the editable text panel.
- **Scope**: Single-image upload (`JPG`, `JPEG`, `PNG`, max 10 MB); PDF processing, user accounts, and persistent history are not included in this MVP.
