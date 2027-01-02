# IndicLens Deployment, Security & Operations Guide

This guide documents local Windows development, production API routing, Docker container configuration, security controls, CI automation, and pre-deployment checks for **IndicLens**.

> [!IMPORTANT]
> **Integration & Verification Scope**
> - **BHASHINI Mode**: Defaults to `BHASHINI_MODE=mock`. Live BHASHINI translation remains disabled until approved credentials (`BHASHINI_INFERENCE_API_KEY`, `BHASHINI_TRANSLATION_SERVICE_ID`) are supplied in runtime environment configuration.
> - **Verified Locally**: FastAPI backend (`pytest`), Next.js `lint`/`tsc`/`build`, same-origin `/api/[...path]` proxy routing, and headless Playwright + `axe-core` browser regression.
> - **Not Yet Verified at Runtime**: GitHub Actions execution (`.github/workflows/ci.yml` and `.github/workflows/docker-smoke.yml` require push to GitHub) and Docker container builds/runtime (Docker Engine is not installed on the local Windows verification host).

---

## 1. Local Windows Development

1. Install **Python 3.11+**, **Node.js 20+**, and **Tesseract OCR** (`eng`, `hin`, `tam` packs).
2. Configure environment files (never commit `.env` or `.env.local`):
   - `backend/.env` from `backend/.env.example` (`BHASHINI_MODE=mock`, optional `TESSERACT_CMD`).
   - `frontend/.env.local` from `frontend/.env.example` (`NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000` for direct local API calls, or leave empty to use the built-in Next.js `/api/*` server proxy with `BACKEND_INTERNAL_URL=http://127.0.0.1:8000`).
3. Start the backend (`uvicorn app.main:app --reload --port 8000`) and frontend (`npm run dev`).

---

## 2. Production API Routing (Build-Time vs. Runtime)

In earlier development builds, `NEXT_PUBLIC_API_BASE_URL` defaulted to `http://127.0.0.1:8000`. Because Next.js inlines `NEXT_PUBLIC_*` variables into client JavaScript at build time, any production browser visiting a hosted app would wrongly attempt to connect to `127.0.0.1:8000` on the visitor's own device.

IndicLens resolves this using a **same-origin server proxy**:

- **Client code (`frontend/src/lib/api.ts`)**: Defaults `NEXT_PUBLIC_API_BASE_URL` to `""` (empty string), issuing same-origin requests to `/api/*`.
- **Next.js API Proxy (`frontend/src/app/api/[...path]/route.ts`)**:
  - Reads **`BACKEND_INTERNAL_URL`** at **runtime** (default `http://127.0.0.1:8000`, e.g., `http://backend:8000` in Docker Compose).
  - Restricts proxying to an explicit allowlist (`health`, `languages`, `ocr/extract`, `translate`, `integrations/bhashini/status`).
  - Enforces bounded body streaming (`MAX_PROXY_BODY_BYTES`, default `11534336` bytes / ~11 MB) and a 45s timeout without exposing any server secrets to client bundles.

---

## 3. Docker & Reverse-Proxy Deployment

### Prerequisites

- Docker Engine and Docker Compose v2 (`docker compose`)

### Build & Startup Commands

Standard 2-service setup (Next.js exposes `127.0.0.1:3000`; FastAPI `backend` stays internal on the Compose network):

```bash
docker compose build
docker compose up -d
```

Optional Nginx reverse-proxy profile (exposes `127.0.0.1:8080`, routing `/api/` directly to `backend:8000` and `/` to `frontend:3000`):

```bash
docker compose --profile proxy up --build -d
```

Stop services:

```bash
docker compose down
```

### Container Details

- **`backend/Dockerfile`**: `python:3.13-slim-bookworm`, installs `tesseract-ocr` + `tesseract-ocr-eng` + `tesseract-ocr-hin` + `tesseract-ocr-tam`, installs exact pinned versions from `backend/requirements.lock`, runs as non-root user `indic`, `--workers 1 --limit-concurrency 32`.
- **`frontend/Dockerfile`**: Multi-stage `node:22-alpine` build (`deps` → `builder` with `NEXT_OUTPUT_STANDALONE=true` and `NEXT_PUBLIC_API_BASE_URL=""` → minimal `runner` running `node server.js` as non-root user `nextjs`).
- **Health Checks**:
  - Backend: `GET http://127.0.0.1:8000/api/health` every `30s`.
  - Frontend: `GET http://127.0.0.1:3000/` every `30s` (starts after backend is healthy).

---

## 4. Environment Variable Reference

### Backend (`backend/.env.example`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `development` | Set to `production` in containers; disables Swagger/ReDoc unless `ENABLE_API_DOCS=true` |
| `CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Comma-separated allowed browser origins |
| `MAX_UPLOAD_SIZE_MB` | `10` | Maximum uploaded image file size (MB) |
| `MAX_MULTIPART_OVERHEAD_BYTES` | `262144` | Allowed multipart envelope overhead above file limit |
| `MAX_JSON_BODY_BYTES` | `262144` | Request body cap for JSON routes (e.g., `/api/translate`) |
| `MAX_IMAGE_PIXELS` / `MAX_IMAGE_DIMENSION` | `25000000` / `10000` | Pillow decompression-bomb and dimension caps |
| `OCR_TIMEOUT_SECONDS` | `30` | Per-document Tesseract execution timeout |
| `OCR_MAX_CONCURRENCY` | `4` | Max concurrent OCR jobs per worker (`asyncio.Semaphore`) |
| `OCR_QUEUE_TIMEOUT_SECONDS` | `10` | Wait timeout for an OCR slot before returning HTTP `503` + `Retry-After` |
| `RATE_LIMIT_ENABLED` | `true` | Enable process-local sliding-window rate limiter |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding window duration in seconds |
| `RATE_LIMIT_OCR_REQUESTS` | `30` | Max `POST /api/ocr/extract` requests per IP per window |
| `RATE_LIMIT_TRANSLATE_REQUESTS` | `60` | Max `POST /api/translate` requests per IP per window |
| `RATE_LIMIT_GENERAL_REQUESTS` | `120` | Max other `/api/*` requests per IP per window (`/api/health` exempted) |
| `TRUST_PROXY_HEADERS` | `false` | Only enable behind trusted reverse proxy listed in `TRUSTED_PROXY_IPS` |
| `TRUSTED_PROXY_IPS` | `""` | Comma-separated IPs or CIDRs (e.g., `127.0.0.1,172.16.0.0/12`) |
| `BHASHINI_MODE` | `mock` | `mock` or `live` |
| `TRANSLATION_PROVIDER` | `auto` | `auto`, `mock`, or `bhashini` |
| `OCR_PROVIDER` | `local` | `local` (Tesseract) or `bhashini` |
| `BHASHINI_PIPELINE_CONFIG_URL` | `https://meity-auth.ulcacontrib.org/...` | ULCA `getModelsPipeline` discovery URL |
| `BHASHINI_PIPELINE_ID` | `""` | ULCA `pipelineId` for dynamic service discovery |
| `BHASHINI_INFERENCE_API_KEY` | `""` | Server-only Dhruva API key |
| `BHASHINI_TRANSLATION_SERVICE_ID` | `""` | Optional static Dhruva translation `serviceId` |
| `BHASHINI_OCR_SERVICE_ID` | `""` | Optional static Dhruva OCR `serviceId` |
| `BHASHINI_OCR_MODALITY` | `printed` | `printed`, `scenic`, or `handwritten` |
| `BHASHINI_ALLOWED_HOSTS` | `dhruva-api.bhashini.gov.in,...` | Strict HTTPS host allowlist preventing SSRF/key leaks |
| `BHASHINI_MAX_TEXT_CHARS` | `5000` | Enforced live gateway character limit (`413` if exceeded) |

### Frontend (`frontend/.env.example`)

| Variable | Kind | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | Build-time | Leave empty for same-origin `/api/*` proxy (recommended for Docker/prod); or `http://127.0.0.1:8000` for direct local dev |
| `BACKEND_INTERNAL_URL` | Runtime (server-only) | Internal FastAPI base URL used by `/api/[...path]/route.ts` |
| `MAX_PROXY_BODY_BYTES` | Runtime (server-only) | Bounded proxy read limit (default `11534336`) |
| `NEXT_PUBLIC_GITHUB_URL` | Build-time | Optional GitHub URL shown in header |

---

## 5. Security Controls & Remaining Limitations

1. **Request-Size Protection**: `RequestSizeLimitMiddleware` (`backend/app/core/security.py`) rejects oversized `Content-Length` headers and streams request chunks incrementally to abort oversized chunked or spoofed-`Content-Length` payloads with HTTP `413` before FastAPI/Starlette multipart buffering completes. The Next.js `/api/[...path]` proxy enforces separate bounded stream caps (`MAX_PROXY_BODY_BYTES` for `/api/ocr/extract`, `MAX_PROXY_JSON_BYTES` default `256 KB` for JSON routes). Always keep edge limits (e.g., Nginx `client_max_body_size 11m`) enabled to protect against slowloris and connection exhaustion at the TCP/TLS layer.
2. **Rate Limiting & Trusted Proxy Topology**:
   - `SlidingWindowRateLimiter` uses bounded `OrderedDict` LRU + stale eviction (`max_buckets=4096`) and is **process-local** in memory. With `--workers 1` in Docker, limits apply consistently per container instance; multi-worker or multi-replica deployments require shared Redis rate limiting or reverse-proxy/WAF limits (`limit_req` in `deploy/nginx.conf`).
   - `TRUST_PROXY_HEADERS` defaults to `false`. Next.js `/api/[...path]` strips/ignores client-supplied `X-Forwarded-For` unless `TRUST_UPSTREAM_PROXY=true` is explicitly set behind a trusted ingress.
   - **2-container Compose topology (`Browser → frontend:3000 → backend:8000`)**: Because standard Web `NextRequest` cannot access raw TCP client socket IPs without an ingress proxy, proxied `/api/*` requests share the `frontend` peer bucket; do not enable `TRUST_PROXY_HEADERS` in this topology.
   - **Nginx proxy profile (`Browser → nginx:8080 → backend:8000` for `/api/*`)**: Nginx enforces per-IP `limit_req`, forwards `/api/*` directly to FastAPI with `$remote_addr` (`X-Real-IP` / `$proxy_add_x_forwarded_for`), and preserves security headers plus `Cache-Control: no-store`. Only when deploying behind such a trusted proxy should `TRUST_PROXY_HEADERS=true` be enabled with `TRUSTED_PROXY_IPS` scoped strictly to that proxy's IP/subnet.
3. **Production Fail-Fast Validation**: When `APP_ENV=production`, `Settings` fails fast on startup if `CORS_ORIGINS` contains `*`, or if `TRUST_PROXY_HEADERS=true` with empty/wildcard/`0.0.0.0/0` `TRUSTED_PROXY_IPS`, and disables interactive `/docs`, `/redoc`, and `/openapi.json` unless `ENABLE_API_DOCS=true`.
4. **OCR Cancellation & Concurrency**: `POST /api/ocr/extract` binds concurrency slot release to background worker future completion (`add_done_callback` + `asyncio.shield`) so disconnecting/cancelling an HTTP client does not prematurely release a busy Tesseract slot while OCR is still running.
5. **Deployment Posture**: IndicLens includes **no user authentication** in this MVP. Local MVP readiness is verified, whereas **public production readiness** still requires container runtime verification, TLS termination (HTTPS), WAF/DDoS protection, shared rate limiting if scaled beyond 1 worker, and organizational authentication/access controls if handling sensitive documents.

---

## 6. CI Workflows (`.github/workflows/`)

- **`.github/workflows/ci.yml`** (least-privilege `contents: read`, runs on push/PR to `main`):
  - **Backend job (`ubuntu-latest`)**: Installs `tesseract-ocr` + `eng`/`hin`/`tam`, Python `3.13`, runs `pip check`, `pytest tests -v`, and verifies local OCR capabilities in `BHASHINI_MODE=mock`.
  - **Frontend job (`ubuntu-latest`)**: Node `22`, `npm ci`, `npm run lint`, `npx tsc --noEmit`, and `npm run build`.
- **`.github/workflows/docker-smoke.yml`** (runs on push/PR to `main`, `timeout-minutes: 15`, no registry push):
  - Validates `docker compose --profile proxy config`, builds `backend` and `frontend` images, starts containers in `BHASHINI_MODE=mock`, verifies health checks, verifies `backend` port `8000` is not published to the host, checks `tesseract --list-langs` (`eng`, `hin`, `tam`), exercises `/api/health`, `/api/languages`, EN/HI/TA OCR, mock translation, `413` oversized upload, `404` unknown route, and optional Nginx `proxy` routing (`8080`), capturing sanitized logs on failure and always tearing down containers (`docker compose --profile proxy down -v --remove-orphans`).
- **CI Execution Status**: Both workflow files are implemented and YAML-validated locally; actual GitHub-hosted runner execution remains unverified until committed and pushed to GitHub.

---

## 7. Dependency Audit Status

- **Frontend (`npm audit` & `npm audit --omit=dev`)**: **`0` vulnerabilities** across both production and development dependencies (remediated via compatible `npm audit fix` patch updates to `minimatch`, `@isaacs/nonrecursive-glob-match`, and `brace-expansion` in `package-lock.json`).
- **Backend (`pip check` & `pip-audit`)**: `pip check` passed with zero broken dependencies. Updated `Pillow` to **`13.1.0`** in `backend/requirements.txt` and `backend/requirements.lock`, resolving **`CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9`** (`ImageMath` TIFF integer overflow); `pip-audit -r backend/requirements.lock` now reports **`No known vulnerabilities found`**.

---

## 8. Browser Regression Testing

A standalone Playwright + `axe-core` regression script (`scripts/browser_regression.mjs`) verifies upload, EN/HI/TA OCR, mock translation, same-language guard, mismatch acknowledgment, manual edit recovery, stale response cancellation, copy/TXT download, mobile `390px` layout, backend offline handling, and WCAG accessibility (`0` axe violations) without adding permanent dependencies to `frontend/package.json`:

```powershell
npm --prefix "$env:TEMP\indic_e2e_tools" install --no-save playwright-core@1.66.1 axe-core@4.14.1
$env:NODE_PATH="$env:TEMP\indic_e2e_tools\node_modules"; node scripts/browser_regression.mjs
```

On Linux/macOS CI or dev machines without system Chrome/Chromium, also run `npx playwright-core@1.66.1 install chromium` once before executing `node scripts/browser_regression.mjs`. Because Playwright browser downloads (~150 MB) and multi-server orchestration add weight to standard CI, this suite runs as a documented standalone command alongside GitHub CI unit/build/Docker smoke jobs.

---

## 9. Troubleshooting & Pre-Deployment Checklist

- **502 Bad Gateway from `/api/*`**: Confirm the backend container is healthy (`/api/health`) and `BACKEND_INTERNAL_URL` resolves inside the network (`http://backend:8000` in Compose).
- **429 Too Many Requests**: Lower request frequency or adjust `RATE_LIMIT_OCR_REQUESTS` / `RATE_LIMIT_TRANSLATE_REQUESTS` for trusted internal test harnesses.
- **422 Tesseract language pack missing**: Verify `tesseract --list-langs` inside the backend container includes `eng`, `hin`, `tam`.
- **Safe Deployment Checklist**:
  - [ ] Confirm `APP_ENV=production` and `CORS_ORIGINS` lists exact production origins (never `*`).
  - [ ] Keep `BHASHINI_MODE=mock` unless live BHASHINI credentials are securely injected via runtime secrets.
  - [ ] Verify HTTPS/TLS termination and edge request-size/rate limits ahead of containers.
  - [ ] Confirm no `.env` files or secrets exist in image layers or version control.
