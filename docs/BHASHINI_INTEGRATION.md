# IndicLens — BHASHINI Integration Architecture & Technical Readiness

This document specifies the Phase 5A BHASHINI ULCA discovery and Dhruva inference integration implemented in IndicLens, separating verified official API contracts and mocked integration tests from pending live credential activation (Phase 5B).

> [!IMPORTANT]
> **Verification & Activation Status**
> - **Default Runtime Mode**: `BHASHINI_MODE=mock`, `TRANSLATION_PROVIDER=auto`, `OCR_PROVIDER=local` (local Tesseract OCR + explicit `DEMO / SIMULATED` translation).
> - **Mocked vs. Live Verification**: All Phase 5A discovery, security allowlist, error-handling, translation, and OCR adapter tests use deterministic mocked HTTP responses (`httpx.MockTransport`). Live upstream execution against BHASHINI gateways remains **unverified** until developer credentials under support ticket **`BHASHINI-TID-0967`** are provisioned and Phase 5B is executed.

---

## 1. Official BHASHINI Documentation Sources

- Getting Started & Onboarding: <https://bhashini-developer-portal.bhashini.co.in/docs/get-started>
- Authentication & Key Management: <https://bhashini-developer-portal.bhashini.co.in/docs/get-started/authentication>
- Model Catalog: <https://bhashini-developer-portal.bhashini.co.in/docs/get-started/models>
- Pipeline Search Call: <https://bhashini-developer-portal.bhashini.co.in/docs/api/pipeline-search-call>
- Pipeline Config Call (Request & Response): <https://bhashini-developer-portal.bhashini.co.in/docs/api/pipeline-config-call>
- Pipeline Compute Call (Request & Response): <https://bhashini-developer-portal.bhashini.co.in/docs/api/pipeline-compute-call>
- Optical Character Recognition (OCR) Call: <https://bhashini-developer-portal.bhashini.co.in/docs/api/optical-character-recognition-call>
- Possible Errors & Retry Guidance: <https://bhashini-developer-portal.bhashini.co.in/docs/api/possible-errors>

---

## 2. Integration Architecture

```text
backend/app/integrations/bhashini/
  security.py   -> URL HTTPS + host allowlist + IP-literal SSRF block, auth header allowlist, secret redaction, jitter backoff
  discovery.py  -> BhashiniDiscoveryClient (POST ULCA getModelsPipeline + bounded TTL cache)
  client.py     -> BhashiniClient (POST Dhruva pipeline for translation & ocr + bounded retries)
  provider.py   -> BhashiniProvider (credential/discovery resolution, modality language checks, truthful status reporting)
```

---

## 3. Authentication & Credential Paths

BHASHINI separates **discovery** credentials from **inference** tokens:

1. **ULCA Discovery + Dynamic Endpoint Mode (recommended once `pipelineId` is issued)**:
   - Sends `userID` and `ulcaApiKey` headers to `BHASHINI_PIPELINE_CONFIG_URL` (`https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline`) with `BHASHINI_PIPELINE_ID`.
   - Parses `pipelineInferenceAPIEndPoint.callbackUrl`, `pipelineInferenceAPIEndPoint.inferenceApiKey.name` / `.value`, `pipelineResponseConfig[].config[].serviceId`, and `languages[]`.
   - Caches parsed pipeline metadata for `BHASHINI_DISCOVERY_CACHE_TTL_SECONDS` (default `3600s`) and automatically invalidates + refreshes once if downstream inference returns HTTP `401` or `403`.
2. **Direct Static Inference Mode**:
   - Sends raw `BHASHINI_INFERENCE_API_KEY` in the `Authorization` header (without `Bearer` prefix, per official portal docs) directly to `BHASHINI_INFERENCE_URL` (`https://dhruva-api.bhashini.gov.in/services/inference/pipeline`) with configured `BHASHINI_TRANSLATION_SERVICE_ID` (and optional `BHASHINI_OCR_SERVICE_ID`).

Secrets stay strictly server-side in `backend/.env` / runtime container environment variables and are never serialized to frontend JavaScript, `/api/health`, `/api/integrations/bhashini/status`, error responses, or logs.

---

## 4. Pipeline Discovery, Translation & OCR Flows

### A. ULCA Pipeline Discovery (`discovery.py`)
- `POST https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline`
- Validates both `BHASHINI_PIPELINE_CONFIG_URL` and returned `callbackUrl` against `BHASHINI_ALLOWED_HOSTS` before transmitting tokens.
- Rejects malformed JSON, missing `pipelineInferenceAPIEndPoint`, disallowed auth header names, missing `pipelineResponseConfig`, or unsupported `(source_language, target_language)` pairs (`HTTP 422`).

### B. Translation Inference (`client.py` + `translation_service.py`)
- Rejects empty inputs (`400`), identical `source_language == target_language` (`400`), and live inputs exceeding `BHASHINI_MAX_TEXT_CHARS` (`5,000` characters per documented Dhruva gateway `413` limit).
- Sends `pipelineTasks` with `taskType: "translation"`, ISO-639-1 `sourceLanguage`/`targetLanguage`, `serviceId`, and `inputData.input: [{"source": text}]`.
- Extracts non-empty `pipelineResponse[?taskType=="translation"].output[0].target`.
- Bounded retries (`BHASHINI_INFERENCE_MAX_RETRIES`, default `0` safe-by-default) apply **only** when explicitly opted in (`> 0`) and strictly to pre-execution rejections (`429`, `503`, `ConnectError`, `ConnectTimeout`), never retrying ambiguous `ReadTimeout`, `500`, or `504` responses or client `400`/`401`/`403`/`404`/`413`/`422` errors. Total elapsed retry wall time is bounded to the configured timeout budget.
- **No silent fallback**: Live translation failures propagate explicit HTTP error statuses (`413`, `422`, `429`, `502`, `503`, `504`) and never substitute mock output.

### C. OCR Inference (`client.py` + `provider.py` + `api/ocr.py`)
- **Default (`OCR_PROVIDER=local`)**: Uses local Tesseract OCR (`eng`, `hin`, `tam` verified) with Pillow validation and safe Unicode normalization.
- **BHASHINI OCR (`OCR_PROVIDER=bhashini` when `BHASHINI_MODE=live`)**:
  - Enforces all Phase 2/4 image safety checks first (10 MB bounded stream, JPG/JPEG/PNG format/MIME/header verification, max 25M pixels / 10,000px dimension).
  - Enforces documented modality language sets (`BHASHINI_OCR_MODALITY=printed|scenic|handwritten`; e.g., Urdu `ur` is excluded for `printed` modality per portal docs and rejected with `422`).
  - Sends base64 `imageContent` under `inputData.image[0]` with `taskType: "ocr"`, `serviceId`, and `modality`, then applies `normalize_ocr_text` while preserving `raw_extracted_text`.
  - **Discovery caveat**: Official `Pipeline Search Call` docs list ASR/Translation/Transliteration/TTS pipeline IDs and document direct OCR `serviceId`s separately (`bhashini/ocr-v2`), so live BHASHINI OCR capability in a developer account remains **unverified** until Phase 5B testing.

---

## 5. Provider Selection & Truthful Status Reporting

| Setting | Options | Default | Behavior |
| --- | --- | --- | --- |
| `BHASHINI_MODE` | `mock`, `live` | `mock` | Controls whether live BHASHINI adapters may execute |
| `TRANSLATION_PROVIDER` | `auto`, `mock`, `bhashini` | `auto` | `auto` selects `mock` in mock mode, `bhashini` in live mode; explicit `bhashini` while `BHASHINI_MODE=mock` fails with `503` |
| `OCR_PROVIDER` | `local`, `bhashini` | `local` | Keeps Tesseract as default OCR engine even when live translation is enabled |

`GET /api/integrations/bhashini/status` separates configuration from operational verification (`translation_live_configured` vs. `translation_live_operational: false`, `ocr_live_configured` vs. `ocr_live_operational: false`, `live_verified: false`).

---

## 6. Security Controls

- **SSRF & Credential Leakage Defense (`security.py`)**: Enforces `https://` only on standard port `443`, forbids embedded URL credentials and trailing-dot hostnames, forbids raw IP literals (blocking `127.0.0.1`, `169.254.169.254`, RFC1918 networks), disables HTTP redirects (`follow_redirects=False`), restricts hostnames to `BHASHINI_ALLOWED_HOSTS` (`dhruva-api.bhashini.gov.in,meity-auth.ulcacontrib.org,api.bhashini.gov.in`), and validates auth header names and values against injection. Note: application-layer hostname allowlisting alone cannot mitigate DNS rebinding (TOCTOU between DNS resolution and socket connection); production deployments should pair it with container/VPC outbound egress firewall rules allowing only verified BHASHINI endpoints.
- **Production Fail-Fast**: When `APP_ENV=production` and `BHASHINI_MODE=live`, `Settings` validates `bhashini_inference_url` and `bhashini_pipeline_config_url` on startup.
- **Redaction & Cache Safety**: Configured keys, user IDs, and discovered tokens (`auth_header_value` hidden from `repr`) are scrubbed (`[REDACTED]`) from upstream error details, HTML error pages are dropped, discovery cache uses bounded LRU (`max_cache_entries=64`) with per-key single-flight locks, and document text/images are never logged.

---

## 7. Credential Requirements & Phase 5B Activation Checklist

**Required from BHASHINI Onboarding (`BHASHINI-TID-0967`):**
1. Approved BHASHINI Developer Account (`userID` + `ulcaApiKey` from *My Profile*).
2. Generated `Inference API Key` (`BHASHINI_INFERENCE_API_KEY`) and/or approved `pipelineId` (`BHASHINI_PIPELINE_ID`).
3. Validated `serviceId` values for target translation pairs (`BHASHINI_TRANSLATION_SERVICE_ID`) and optional OCR (`BHASHINI_OCR_SERVICE_ID`).

**Phase 5B Live Activation Checklist:**
- [ ] Store issued credentials only in `backend/.env` or runtime secret manager (`BHASHINI_MODE=live`).
- [ ] Confirm `GET /api/integrations/bhashini/status` reports `translation_live_configured: true` without exposing secret values.
- [ ] Execute an authorized test call for `en → hi`, `hi → en`, and `en → ta` translation and inspect latency, error codes, and Unicode fidelity.
- [ ] Verify whether the provisioned `pipelineId` / `serviceId` supports printed Indic OCR before enabling `OCR_PROVIDER=bhashini`.
- [ ] Keep Phase 4 upload limits, rate limits, security headers, and local Tesseract fallback policies intact.
