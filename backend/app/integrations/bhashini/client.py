"""HTTP client for the BHASHINI Dhruva pipeline inference API."""

from __future__ import annotations

import base64
import logging
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger(__name__)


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
    - https://bhashini-developer-portal.bhashini.co.in/docs/api/optical-character-recognition-call
    """

    def __init__(
        self,
        inference_url: str,
        inference_api_key: str,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._inference_url = inference_url
        self._inference_api_key = inference_api_key
        self._timeout_seconds = timeout_seconds

    def _build_headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": self._inference_api_key,
        }

    async def _post_pipeline(self, payload: Dict[str, Any], task_label: str) -> Dict[str, Any]:
        logger.info("Sending BHASHINI %s inference request", task_label)

        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.post(
                    self._inference_url,
                    headers=self._build_headers(),
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            logger.warning("BHASHINI %s request timed out after %.1fs", task_label, self._timeout_seconds)
            raise BhashiniClientError(
                f"BHASHINI {task_label} request timed out after {self._timeout_seconds:.0f}s.",
                status_code=504,
            ) from exc
        except httpx.RequestError as exc:
            logger.warning("BHASHINI %s network error: %s", task_label, type(exc).__name__)
            raise BhashiniClientError(
                f"Unable to reach BHASHINI inference endpoint for {task_label}.",
                status_code=502,
                detail=type(exc).__name__,
            ) from exc

        if response.status_code in (401, 403):
            logger.warning("BHASHINI %s authentication rejected (HTTP %s)", task_label, response.status_code)
            raise BhashiniClientError(
                "BHASHINI authentication failed. Verify BHASHINI_INFERENCE_API_KEY.",
                status_code=502,
                detail=f"Upstream HTTP {response.status_code}",
            )

        if response.status_code >= 400:
            upstream_message = self._extract_upstream_error(response)
            logger.warning(
                "BHASHINI %s request failed with HTTP %s",
                task_label,
                response.status_code,
            )
            raise BhashiniClientError(
                f"BHASHINI {task_label} pipeline returned an error (HTTP {response.status_code}).",
                status_code=502,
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

    @staticmethod
    def _extract_upstream_error(response: httpx.Response) -> str:
        try:
            body = response.json()
            if isinstance(body, dict):
                for key in ("message", "detail", "error"):
                    if key in body and isinstance(body[key], str):
                        return body[key]
        except ValueError:
            pass
        return response.text[:300] if response.text else f"HTTP {response.status_code}"

    async def run_ocr(self, image_bytes: bytes, source_language: str, service_id: str) -> str:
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
                    if isinstance(target_text, str):
                        return target_text

        raise BhashiniClientError(
            "BHASHINI translation response did not contain translated output.",
            status_code=502,
        )
