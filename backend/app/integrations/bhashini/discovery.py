"""ULCA Pipeline Config discovery client with bounded TTL caching and trust validation."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional, Set, Tuple
from weakref import WeakKeyDictionary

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

RETRYABLE_DISCOVERY_STATUSES = frozenset({429, 500, 502, 503, 504})
DiscoveryCacheKey = Tuple[str, str, Tuple[str, ...], str]


class BhashiniDiscoveryError(Exception):
    """Error raised when ULCA pipeline discovery fails or returns invalid data."""

    def __init__(self, message: str, status_code: int = 502, detail: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class DiscoveredService:
    task_type: str
    service_id: str
    model_id: Optional[str]
    source_language: str
    target_language: Optional[str] = None


@dataclass(frozen=True)
class PipelineDiscoveryResult:
    pipeline_id: str
    callback_url: str
    auth_header_name: str
    auth_header_value: str = field(repr=False)
    translation_services: Dict[Tuple[str, str], DiscoveredService]
    ocr_services: Dict[str, DiscoveredService]
    declared_translation_pairs: Set[Tuple[str, str]]
    declared_ocr_languages: Set[str]
    fetched_at: float
    expires_at: float

    def resolve_translation_service(self, source_language: str, target_language: str) -> DiscoveredService:
        pair = (source_language, target_language)
        if pair in self.translation_services:
            return self.translation_services[pair]

        if self.declared_translation_pairs and pair not in self.declared_translation_pairs:
            raise BhashiniDiscoveryError(
                f"BHASHINI pipeline '{self.pipeline_id}' does not support translation from "
                f"'{source_language}' to '{target_language}'.",
                status_code=422,
            )

        raise BhashiniDiscoveryError(
            f"No translation serviceId found in pipeline '{self.pipeline_id}' for "
            f"'{source_language}' -> '{target_language}'.",
            status_code=422,
        )

    def resolve_ocr_service(self, source_language: str) -> DiscoveredService:
        if source_language in self.ocr_services:
            return self.ocr_services[source_language]

        raise BhashiniDiscoveryError(
            f"BHASHINI pipeline '{self.pipeline_id}' does not advertise an OCR serviceId for "
            f"source language '{source_language}'.",
            status_code=422,
        )


class BhashiniDiscoveryClient:
    """Client for ULCA `getModelsPipeline` config discovery with bounded LRU/TTL cache and single-flight locks."""

    def __init__(
        self,
        config_url: str,
        user_id: str,
        ulca_api_key: str,
        allowed_hosts: Set[str],
        timeout_seconds: float = 30.0,
        cache_ttl_seconds: int = 3600,
        max_cache_entries: int = 64,
        max_retries: int = 2,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._config_url = config_url
        self._user_id = user_id
        self._ulca_api_key = ulca_api_key
        self._allowed_hosts = allowed_hosts
        self._timeout_seconds = timeout_seconds
        self._cache_ttl_seconds = max(1, cache_ttl_seconds)
        self._max_cache_entries = max(1, max_cache_entries)
        self._max_retries = max(0, max_retries)
        self._transport = transport
        self._clock = clock_fn
        self._sleep = sleep_fn
        self._cache: OrderedDict[DiscoveryCacheKey, PipelineDiscoveryResult] = OrderedDict()
        self._loop_locks: WeakKeyDictionary[
            asyncio.AbstractEventLoop, Dict[DiscoveryCacheKey, asyncio.Lock]
        ] = WeakKeyDictionary()

    def __repr__(self) -> str:
        return (
            f"BhashiniDiscoveryClient(config_url={self._config_url!r}, "
            f"cache_entries={len(self._cache)}, max_cache_entries={self._max_cache_entries})"
        )

    def _get_lock(self, key: DiscoveryCacheKey) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        per_loop = self._loop_locks.get(loop)
        if per_loop is None:
            per_loop = {}
            self._loop_locks[loop] = per_loop
        lock = per_loop.get(key)
        if lock is None:
            lock = asyncio.Lock()
            per_loop[key] = lock
        return lock

    def _purge_expired(self, now: float) -> None:
        expired = [k for k, entry in self._cache.items() if entry.expires_at <= now]
        for key in expired:
            self._cache.pop(key, None)

    def invalidate(self, pipeline_id: Optional[str] = None) -> None:
        """Clear cached discovery results globally or for a specific pipeline ID."""
        if pipeline_id is None:
            self._cache.clear()
            return
        stale_keys = [k for k in self._cache if k[1] == pipeline_id]
        for key in stale_keys:
            self._cache.pop(key, None)

    def _build_headers(self, clean_user_id: str, clean_ulca_key: str) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "userID": clean_user_id,
            "ulcaApiKey": clean_ulca_key,
        }

    def _secret_values(self) -> Tuple[str, ...]:
        return (self._user_id, self._ulca_api_key)

    async def get_pipeline_config(
        self,
        pipeline_id: str,
        tasks: Tuple[str, ...] = ("translation",),
        force_refresh: bool = False,
    ) -> PipelineDiscoveryResult:
        """Fetch or return cached validated pipeline config for requested task types."""
        clean_pipeline_id = (pipeline_id or "").strip()
        if not clean_pipeline_id:
            raise BhashiniDiscoveryError(
                "BHASHINI_PIPELINE_ID is required for pipeline discovery.",
                status_code=503,
            )

        if not self._user_id.strip() or not self._ulca_api_key.strip():
            raise BhashiniDiscoveryError(
                "BHASHINI_USER_ID and BHASHINI_ULCA_API_KEY are required for pipeline discovery.",
                status_code=503,
            )

        try:
            clean_user_id = validate_auth_header_value(self._user_id)
            clean_ulca_key = validate_auth_header_value(self._ulca_api_key)
            validated_config_url = validate_bhashini_endpoint_url(
                self._config_url,
                allowed_hosts=self._allowed_hosts,
                label="pipeline config",
            )
        except BhashiniSecurityError as exc:
            raise BhashiniDiscoveryError(str(exc), status_code=502) from exc

        normalized_tasks = tuple(sorted({t.strip() for t in tasks if t.strip()}))
        if not normalized_tasks:
            raise BhashiniDiscoveryError("At least one pipeline taskType is required.", status_code=400)

        cred_digest = hashlib.sha256(
            f"{clean_user_id}:{clean_ulca_key}".encode("utf-8")
        ).hexdigest()[:16]
        cache_key: DiscoveryCacheKey = (
            validated_config_url,
            clean_pipeline_id,
            normalized_tasks,
            cred_digest,
        )

        lock = self._get_lock(cache_key)
        async with lock:
            now = self._clock()
            self._purge_expired(now)

            if not force_refresh:
                cached = self._cache.get(cache_key)
                if cached is not None and cached.expires_at > now:
                    self._cache.move_to_end(cache_key)
                    return cached

            payload: Dict[str, Any] = {
                "pipelineTasks": [{"taskType": t} for t in normalized_tasks],
                "pipelineRequestConfig": {"pipelineId": clean_pipeline_id},
            }

            data = await self._post_discovery(
                validated_config_url,
                payload,
                clean_user_id=clean_user_id,
                clean_ulca_key=clean_ulca_key,
            )
            fetched_at = self._clock()
            parsed = self._parse_discovery_response(data, clean_pipeline_id, fetched_at=fetched_at)

            self._purge_expired(fetched_at)
            if cache_key not in self._cache:
                while len(self._cache) >= self._max_cache_entries:
                    self._cache.popitem(last=False)
            self._cache[cache_key] = parsed
            self._cache.move_to_end(cache_key)
            return parsed

    async def _post_discovery(
        self,
        url: str,
        payload: Dict[str, Any],
        clean_user_id: str,
        clean_ulca_key: str,
    ) -> Dict[str, Any]:
        # Bound overall discovery retry wall-clock duration
        total_budget = max(self._timeout_seconds, self._timeout_seconds * (self._max_retries + 1))
        deadline = self._clock() + total_budget
        last_error: Optional[BhashiniDiscoveryError] = None

        for attempt in range(self._max_retries + 1):
            remaining = deadline - self._clock()
            if remaining <= 0:
                break
            attempt_timeout = min(self._timeout_seconds, remaining)

            logger.info(
                "Requesting BHASHINI ULCA pipeline config (attempt %d/%d)",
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
                        url,
                        headers=self._build_headers(clean_user_id, clean_ulca_key),
                        json=payload,
                    )
            except httpx.TimeoutException as exc:
                last_error = BhashiniDiscoveryError(
                    f"BHASHINI pipeline discovery timed out after {self._timeout_seconds:.0f}s.",
                    status_code=504,
                )
                if attempt < self._max_retries:
                    delay = compute_backoff_delay(attempt)
                    if self._clock() + delay < deadline:
                        await self._sleep(delay)
                        continue
                raise last_error from exc
            except httpx.RequestError as exc:
                last_error = BhashiniDiscoveryError(
                    "Unable to reach BHASHINI ULCA pipeline config endpoint.",
                    status_code=502,
                    detail=type(exc).__name__,
                )
                if attempt < self._max_retries:
                    delay = compute_backoff_delay(attempt)
                    if self._clock() + delay < deadline:
                        await self._sleep(delay)
                        continue
                raise last_error from exc

            if response.status_code in (401, 403):
                raise BhashiniDiscoveryError(
                    "BHASHINI ULCA discovery authentication failed. Verify BHASHINI_USER_ID and BHASHINI_ULCA_API_KEY.",
                    status_code=502,
                    detail=f"Upstream HTTP {response.status_code}",
                )

            if response.status_code in RETRYABLE_DISCOVERY_STATUSES and attempt < self._max_retries:
                delay = compute_backoff_delay(
                    attempt,
                    retry_after_header=response.headers.get("retry-after"),
                )
                if self._clock() + delay < deadline:
                    await self._sleep(delay)
                    continue

            if response.status_code == 429:
                raise BhashiniDiscoveryError(
                    "BHASHINI ULCA pipeline discovery rate limit exceeded (HTTP 429).",
                    status_code=429,
                )

            if response.status_code == 504:
                raise BhashiniDiscoveryError(
                    "BHASHINI ULCA pipeline discovery gateway timed out (HTTP 504).",
                    status_code=504,
                )

            if response.status_code >= 400:
                safe_detail = self._extract_safe_error_detail(response)
                raise BhashiniDiscoveryError(
                    f"BHASHINI pipeline discovery returned an error (HTTP {response.status_code}).",
                    status_code=502,
                    detail=safe_detail,
                )

            try:
                data = response.json()
            except ValueError as exc:
                raise BhashiniDiscoveryError(
                    "BHASHINI pipeline discovery returned invalid JSON.",
                    status_code=502,
                ) from exc

            if not isinstance(data, dict):
                raise BhashiniDiscoveryError(
                    "BHASHINI pipeline discovery response must be a JSON object.",
                    status_code=502,
                )
            return data

        if last_error is not None:
            raise last_error
        raise BhashiniDiscoveryError(
            "BHASHINI pipeline discovery exceeded total request timeout budget.",
            status_code=504,
        )

    def _extract_safe_error_detail(self, response: httpx.Response) -> str:
        secrets = self._secret_values()
        fallback = f"Upstream HTTP {response.status_code}"
        try:
            body = response.json()
            if isinstance(body, dict):
                for key in ("message", "detail", "error"):
                    val = body.get(key)
                    if isinstance(val, str):
                        return sanitize_error_detail(val, secrets, fallback)
        except ValueError:
            pass
        return fallback

    def _parse_discovery_response(
        self,
        data: Dict[str, Any],
        pipeline_id: str,
        fetched_at: float,
    ) -> PipelineDiscoveryResult:
        endpoint_obj = data.get("pipelineInferenceAPIEndPoint")
        if not isinstance(endpoint_obj, dict):
            raise BhashiniDiscoveryError(
                "BHASHINI discovery response missing 'pipelineInferenceAPIEndPoint'.",
                status_code=502,
            )

        raw_callback_url = endpoint_obj.get("callbackUrl")
        if not isinstance(raw_callback_url, str) or not raw_callback_url.strip():
            raise BhashiniDiscoveryError(
                "BHASHINI discovery response missing valid 'callbackUrl'.",
                status_code=502,
            )

        try:
            callback_url = validate_bhashini_endpoint_url(
                raw_callback_url,
                allowed_hosts=self._allowed_hosts,
                label="discovered inference callback",
            )
        except BhashiniSecurityError as exc:
            raise BhashiniDiscoveryError(str(exc), status_code=502) from exc

        api_key_obj = endpoint_obj.get("inferenceApiKey")
        if not isinstance(api_key_obj, dict):
            raise BhashiniDiscoveryError(
                "BHASHINI discovery response missing 'inferenceApiKey' object.",
                status_code=502,
            )

        raw_header_name = api_key_obj.get("name")
        raw_header_value = api_key_obj.get("value")
        if not isinstance(raw_header_name, str) or not isinstance(raw_header_value, str):
            raise BhashiniDiscoveryError(
                "BHASHINI discovery response contained incomplete 'inferenceApiKey' fields.",
                status_code=502,
            )

        try:
            auth_header_name = validate_auth_header_name(raw_header_name)
            auth_header_value = validate_auth_header_value(raw_header_value)
        except BhashiniSecurityError as exc:
            raise BhashiniDiscoveryError(str(exc), status_code=502) from exc

        response_configs = data.get("pipelineResponseConfig")
        if not isinstance(response_configs, list):
            raise BhashiniDiscoveryError(
                "BHASHINI discovery response missing 'pipelineResponseConfig' array.",
                status_code=502,
            )

        translation_services: Dict[Tuple[str, str], DiscoveredService] = {}
        ocr_services: Dict[str, DiscoveredService] = {}

        for task_entry in response_configs:
            if not isinstance(task_entry, dict):
                continue
            task_type = task_entry.get("taskType")
            configs = task_entry.get("config")
            if not isinstance(task_type, str) or not isinstance(configs, list):
                continue

            for item in configs:
                if not isinstance(item, dict):
                    continue
                service_id = item.get("serviceId")
                lang_obj = item.get("language")
                if not isinstance(service_id, str) or not service_id.strip() or not isinstance(lang_obj, dict):
                    continue
                src_lang = lang_obj.get("sourceLanguage")
                tgt_lang = lang_obj.get("targetLanguage")
                model_id = item.get("modelId") if isinstance(item.get("modelId"), str) else None
                if not isinstance(src_lang, str) or not src_lang.strip():
                    continue

                src_norm = src_lang.strip().lower()
                if task_type == "translation" and isinstance(tgt_lang, str) and tgt_lang.strip():
                    tgt_norm = tgt_lang.strip().lower()
                    translation_services.setdefault(
                        (src_norm, tgt_norm),
                        DiscoveredService(
                            task_type="translation",
                            service_id=service_id.strip(),
                            model_id=model_id,
                            source_language=src_norm,
                            target_language=tgt_norm,
                        ),
                    )
                elif task_type == "ocr":
                    ocr_services.setdefault(
                        src_norm,
                        DiscoveredService(
                            task_type="ocr",
                            service_id=service_id.strip(),
                            model_id=model_id,
                            source_language=src_norm,
                        ),
                    )

        declared_pairs: Set[Tuple[str, str]] = set(translation_services.keys())
        declared_ocr_langs: Set[str] = set(ocr_services.keys())
        languages_raw = data.get("languages")
        if isinstance(languages_raw, list):
            for lang_entry in languages_raw:
                if not isinstance(lang_entry, dict):
                    continue
                src = lang_entry.get("sourceLanguage")
                targets = lang_entry.get("targetLanguageList")
                if isinstance(src, str) and src.strip():
                    src_norm = src.strip().lower()
                    if isinstance(targets, list):
                        for tgt in targets:
                            if isinstance(tgt, str) and tgt.strip():
                                declared_pairs.add((src_norm, tgt.strip().lower()))

        return PipelineDiscoveryResult(
            pipeline_id=pipeline_id,
            callback_url=callback_url,
            auth_header_name=auth_header_name,
            auth_header_value=auth_header_value,
            translation_services=translation_services,
            ocr_services=ocr_services,
            declared_translation_pairs=declared_pairs,
            declared_ocr_languages=declared_ocr_langs,
            fetched_at=fetched_at,
            expires_at=fetched_at + self._cache_ttl_seconds,
        )
