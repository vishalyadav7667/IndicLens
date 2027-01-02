"""HTTP client for the BHASHINI Dhruva pipeline inference API."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from typing import Any, Awaitable, Callable, Dict, Iterable, Optional, Set, Tuple

import httpx

from app.integrations.bhashini.security import (
    BhashiniSecurityError,
    compute_backoff_delay,
    sanitize_error_detail,
    validate_auth_header_name,
    validate_auth_header_value,
    validate_bhashini_endpoint_url,
)

logger = logging.getLogger(__name__)

DEFAULT_ALLOWED_INFERENCE_HOSTS = frozenset(
    {
        "dhruva-api.bhashini.gov.in",
        "meity-auth.ulcacontrib.org",
        "api.bhashini.gov.in",
    }
)
# Only retry explicit pre-execution rejections (429 rate-limit / 503 unavailable) when opted in;
# never auto-retry ambiguous ReadTimeout, 500, or 504 on POST inference calls.
RETRYABLE_INFERENCE_STATUSES = frozenset({429, 503})


class BhashiniClientError(Exception):
    """Error raised when BHASHINI API configuration or upstream request fails."""

    def __init__(self, message: str, status_code: int = 502, detail: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail


class BhashiniClient:
    """Async client implementing BHASHINI Dhruva inference pipeline calls.

    Documentation:
    - https://bhashini-developer-portal.bhashini.co.in/docs/get-started
    - https://bhashini-developer-portal.bhashini.co.in/docs/api/pipeline-compute-call
    - https://bhashini-developer-portal.bhashini.co.in/docs/api/optical-character-recognition-call
    """

    def __init__(
        self,
        inference_url: str,
        inference_api_key: str,
        timeout_seconds: float = 30.0,
        auth_header_name: str = "Authorization",
        allowed_hosts: Optional[Set[str]] = None,
        max_retries: int = 0,
        extra_secrets: Iterable[str] = (),
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._inference_url = inference_url
        self._inference_api_key = inference_api_key
        self._timeout_seconds = timeout_seconds
        self._auth_header_name = auth_header_name
        self._allowed_hosts = (
            set(allowed_hosts) if allowed_hosts is not None else set(DEFAULT_ALLOWED_INFERENCE_HOSTS)
        )
        self._max_retries = max(0, max_retries)
        self._extra_secrets = tuple(s for s in extra_secrets if s)
        self._transport = transport
        self._sleep = sleep_fn
        self._clock = clock_fn

    def __repr__(self) -> str:
        return (
            f"BhashiniClient(inference_url={self._inference_url!r}, "
            f"auth_header_name={self._auth_header_name!r}, max_retries={self._max_retries})"
        )

    def _build_headers(self, header_name: str, header_value: str) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            header_name: header_value,
        }

    def _validate_target(self) -> Tuple[str, str, str]:
        try:
            validated_url = validate_bhashini_endpoint_url(
                self._inference_url,
                allowed_hosts=self._allowed_hosts,
                label="inference",
            )
            validated_header = validate_auth_header_name(self._auth_header_name)
            validated_value = validate_auth_header_value(self._inference_api_key)
        except BhashiniSecurityError as exc:
            raise BhashiniClientError(str(exc), status_code=502) from exc
        return validated_url, validated_header, validated_value

    async def _post_pipeline(self, payload: Dict[str, Any], task_label: str) -> Dict[str, Any]:
        validated_url, validated_header, validated_value = self._validate_target()
        # Bound total elapsed wall-clock budget across any bounded pre-execution retries
        total_budget = max(self._timeout_seconds, self._timeout_seconds * (1 + min(1, self._max_retries)))
        deadline = self._clock() + total_budget

        for attempt in range(self._max_retries + 1):
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise BhashiniClientError(
                    f"BHASHINI {task_label} request exceeded timeout budget.",
                    status_code=504,
                )
            attempt_timeout = min(self._timeout_seconds, remaining)

            logger.info(
                "Sending BHASHINI %s inference request (attempt %d/%d)",
                task_label,
                attempt + 1,
                self._max_retries + 1,
            )

            try:
                async with httpx.AsyncClient(
                    timeout=attempt_timeout,
                    transport=self._transport,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(
                        validated_url,
                        headers=self._build_headers(validated_header, validated_value),
                        json=payload,
                    )
            except httpx.ConnectTimeout as exc:
                logger.warning(
                    "BHASHINI %s connection timed out after %.1fs",
                    task_label,
                    attempt_timeout,
                )
                if attempt < self._max_retries:
                    delay = compute_backoff_delay(attempt)
                    if self._clock() + delay < deadline:
                        await self._sleep(delay)
                        continue
                raise BhashiniClientError(
                    f"BHASHINI {task_label} request timed out after {self._timeout_seconds:.0f}s.",
                    status_code=504,
                ) from exc
            except httpx.TimeoutException as exc:
                # Ambiguous post-send timeout: do not retry to avoid duplicating completed inference
                logger.warning(
                    "BHASHINI %s request timed out after %.1fs",
                    task_label,
                    attempt_timeout,
                )
                raise BhashiniClientError(
                    f"BHASHINI {task_label} request timed out after {self._timeout_seconds:.0f}s.",
                    status_code=504,
                ) from exc
            except httpx.ConnectError as exc:
                logger.warning("BHASHINI %s connect error: %s", task_label, type(exc).__name__)
                if attempt < self._max_retries:
                    delay = compute_backoff_delay(attempt)
                    if self._clock() + delay < deadline:
                        await self._sleep(delay)
                        continue
                raise BhashiniClientError(
                    f"Unable to reach BHASHINI inference endpoint for {task_label}.",
                    status_code=502,
                    detail=type(exc).__name__,
                ) from exc
            except httpx.RequestError as exc:
                logger.warning("BHASHINI %s network error: %s", task_label, type(exc).__name__)
                raise BhashiniClientError(
                    f"Unable to reach BHASHINI inference endpoint for {task_label}.",
                    status_code=502,
                    detail=type(exc).__name__,
                ) from exc

            if response.status_code in (401, 403):
                logger.warning(
                    "BHASHINI %s authentication rejected (HTTP %s)",
                    task_label,
                    response.status_code,
                )
                message = (
                    "BHASHINI authentication failed. Verify BHASHINI_INFERENCE_API_KEY."
                    if response.status_code == 401
                    else "BHASHINI authorization forbidden (HTTP 403). Account verification or service tier permission may be pending."
                )
                raise BhashiniClientError(
                    message,
                    status_code=502,
                    detail=f"Upstream HTTP {response.status_code}",
                )

            if response.status_code in RETRYABLE_INFERENCE_STATUSES and attempt < self._max_retries:
                delay = compute_backoff_delay(
                    attempt,
                    retry_after_header=response.headers.get("retry-after"),
                )
                if self._clock() + delay < deadline:
                    logger.warning(
                        "BHASHINI %s transient HTTP %s; scheduling bounded retry",
                        task_label,
                        response.status_code,
                    )
                    await self._sleep(delay)
                    continue

            if response.status_code == 429:
                raise BhashiniClientError(
                    f"BHASHINI {task_label} rate limit exceeded (HTTP 429). Retry shortly.",
                    status_code=429,
                    detail="Upstream HTTP 429",
                )

            if response.status_code == 413:
                raise BhashiniClientError(
                    f"BHASHINI {task_label} payload exceeded upstream gateway size limit (HTTP 413).",
                    status_code=413,
                    detail=self._extract_upstream_error(response),
                )

            if response.status_code == 504:
                raise BhashiniClientError(
                    f"BHASHINI {task_label} request timed out at upstream gateway (HTTP 504).",
                    status_code=504,
                    detail="Upstream HTTP 504",
                )

            if response.status_code >= 400:
                upstream_message = self._extract_upstream_error(response)
                logger.warning(
                    "BHASHINI %s request failed with HTTP %s",
                    task_label,
                    response.status_code,
                )
                mapped_status = 422 if response.status_code in (400, 422) else 502
                raise BhashiniClientError(
                    f"BHASHINI {task_label} pipeline returned an error (HTTP {response.status_code}).",
                    status_code=mapped_status,
                    detail=upstream_message,
                )

            try:
                data = response.json()
            except ValueError as exc:
                raise BhashiniClientError(
                    f"BHASHINI {task_label} returned invalid JSON.",
                    status_code=502,
                ) from exc

            if not isinstance(data, dict) or not isinstance(data.get("pipelineResponse"), list):
                raise BhashiniClientError(
                    f"BHASHINI {task_label} response did not contain a valid 'pipelineResponse' array.",
                    status_code=502,
                )

            return data

        raise BhashiniClientError(
            f"BHASHINI {task_label} inference failed after retries.",
            status_code=502,
        )

    def _extract_upstream_error(self, response: httpx.Response) -> str:
        secrets = (self._inference_api_key, *self._extra_secrets)
        fallback = f"Upstream HTTP {response.status_code}"
        try:
            body = response.json()
            if isinstance(body, dict):
                for key in ("message", "detail", "error"):
                    if key in body and isinstance(body[key], str):
                        return sanitize_error_detail(body[key], secrets, fallback)
                if isinstance(body.get("error"), dict) and isinstance(body["error"].get("message"), str):
                    return sanitize_error_detail(body["error"]["message"], secrets, fallback)
        except ValueError:
            pass
        return fallback

    async def run_ocr(
        self,
        image_bytes: bytes,
        source_language: str,
        service_id: str,
        modality: str = "printed",
    ) -> str:
        """Execute BHASHINI OCR pipeline task and return extracted source text."""
        encoded_image = base64.b64encode(image_bytes).decode("ascii")
        payload = {
            "pipelineTasks": [
                {
                    "taskType": "ocr",
                    "config": {
                        "language": {
                            "sourceLanguage": source_language,
                        },
                        "serviceId": service_id,
                        "modality": modality,
                    },
                }
            ],
            "inputData": {
                "image": [
                    {
                        "imageContent": encoded_image,
                    }
                ]
            },
        }

        data = await self._post_pipeline(payload, task_label="OCR")
        for task in data["pipelineResponse"]:
            if isinstance(task, dict) and task.get("taskType") == "ocr":
                outputs = task.get("output") or []
                if isinstance(outputs, list) and outputs and isinstance(outputs[0], dict):
                    source_text = outputs[0].get("source")
                    if isinstance(source_text, str):
                        return source_text

        raise BhashiniClientError(
            "BHASHINI OCR response did not contain extracted text output.",
            status_code=502,
        )

    async def run_translation(
        self,
        text: str,
        source_language: str,
        target_language: str,
        service_id: str,
    ) -> str:
        """Execute BHASHINI translation pipeline task and return translated target text."""
        payload = {
            "pipelineTasks": [
                {
                    "taskType": "translation",
                    "config": {
                        "language": {
                            "sourceLanguage": source_language,
                            "targetLanguage": target_language,
                        },
                        "serviceId": service_id,
                    },
                }
            ],
            "inputData": {
                "input": [
                    {
                        "source": text,
                    }
                ]
            },
        }

        data = await self._post_pipeline(payload, task_label="translation")
        for task in data["pipelineResponse"]:
            if isinstance(task, dict) and task.get("taskType") == "translation":
                outputs = task.get("output") or []
                if isinstance(outputs, list) and outputs and isinstance(outputs[0], dict):
                    target_text = outputs[0].get("target")
                    if isinstance(target_text, str) and target_text.strip():
                        return target_text

        raise BhashiniClientError(
            "BHASHINI translation response did not contain translated output.",
            status_code=502,
        )
