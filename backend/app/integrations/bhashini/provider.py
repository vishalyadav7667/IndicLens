"""Provider adapter managing BHASHINI readiness, ULCA pipeline discovery, and inference calls."""

from __future__ import annotations

from typing import Optional

from app.core.config import Settings, get_settings
from app.integrations.bhashini.client import BhashiniClient, BhashiniClientError
from app.integrations.bhashini.discovery import BhashiniDiscoveryClient, BhashiniDiscoveryError
from app.models import BhashiniStatusResponse

# Documented modality language sets from BHASHINI OCR documentation
BHASHINI_OCR_LANGUAGES_BY_MODALITY = {
    "printed": frozenset({"as", "bn", "en", "gu", "hi", "kn", "ml", "mr", "or", "pa", "ta", "te"}),
    "scenic": frozenset({"as", "bn", "gu", "hi", "kn", "ml", "mr", "or", "pa", "ta", "te", "ur"}),
    "handwritten": frozenset({"as", "gu", "hi", "kn", "ml", "mr", "or", "pa", "ta", "te", "ur"}),
}


class BhashiniProvider:
    """Adapter around BHASHINI ULCA pipeline discovery and Dhruva inference APIs."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        discovery_client: Optional[BhashiniDiscoveryClient] = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._discovery_client = discovery_client

    def _get_discovery_client(self) -> BhashiniDiscoveryClient:
        if self._discovery_client is not None:
            return self._discovery_client
        cfg = self._settings
        self._discovery_client = BhashiniDiscoveryClient(
            config_url=cfg.bhashini_pipeline_config_url,
            user_id=cfg.bhashini_user_id.strip(),
            ulca_api_key=cfg.bhashini_ulca_api_key.strip(),
            allowed_hosts=cfg.bhashini_allowed_hosts,
            timeout_seconds=cfg.bhashini_timeout_seconds,
            cache_ttl_seconds=cfg.bhashini_discovery_cache_ttl_seconds,
            max_retries=cfg.bhashini_discovery_max_retries,
        )
        return self._discovery_client

    def _has_discovery_config(self) -> bool:
        cfg = self._settings
        return bool(
            cfg.bhashini_user_id.strip()
            and cfg.bhashini_ulca_api_key.strip()
            and cfg.bhashini_pipeline_id.strip()
        )

    def _has_direct_translation_config(self) -> bool:
        cfg = self._settings
        return bool(
            cfg.bhashini_inference_api_key.strip()
            and cfg.bhashini_translation_service_id.strip()
        )

    def _has_direct_ocr_config(self) -> bool:
        cfg = self._settings
        return bool(
            cfg.bhashini_inference_api_key.strip()
            and cfg.bhashini_ocr_service_id.strip()
        )

    def get_status(self) -> BhashiniStatusResponse:
        """Return non-secret configuration and capability status for BHASHINI."""
        cfg = self._settings
        api_key_set = bool(cfg.bhashini_inference_api_key.strip())
        user_id_set = bool(cfg.bhashini_user_id.strip())
        ulca_key_set = bool(cfg.bhashini_ulca_api_key.strip())
        pipeline_id_set = bool(cfg.bhashini_pipeline_id.strip())
        ocr_service_set = bool(cfg.bhashini_ocr_service_id.strip())
        translation_service_set = bool(cfg.bhashini_translation_service_id.strip())

        discovery_configured = user_id_set and ulca_key_set and pipeline_id_set
        translation_configured = (
            cfg.bhashini_mode == "live"
            and cfg.effective_translation_provider == "bhashini"
            and (self._has_direct_translation_config() or discovery_configured)
        )
        ocr_configured = (
            cfg.bhashini_mode == "live"
            and cfg.ocr_provider == "bhashini"
            and (self._has_direct_ocr_config() or discovery_configured)
        )

        if cfg.bhashini_mode == "mock":
            message = (
                "Running in explicit DEMO / MOCK mode (BHASHINI_MODE=mock). "
                "Live BHASHINI translation is not configured yet. Register for developer access "
                "and add your API credentials to enable live translation."
            )
        elif not translation_configured:
            if not api_key_set and not discovery_configured:
                message = (
                    "BHASHINI_MODE is set to 'live', but neither direct inference credentials "
                    "(BHASHINI_INFERENCE_API_KEY + BHASHINI_TRANSLATION_SERVICE_ID) nor ULCA pipeline "
                    "discovery credentials (BHASHINI_USER_ID + BHASHINI_ULCA_API_KEY + BHASHINI_PIPELINE_ID) "
                    "are configured."
                )
            else:
                message = (
                    "BHASHINI credentials detected, but BHASHINI_TRANSLATION_SERVICE_ID (or ULCA "
                    "BHASHINI_PIPELINE_ID discovery config) is incomplete."
                )
        else:
            message = (
                "BHASHINI live translation configuration is present, but upstream execution has not "
                "been verified with authorized credentials in this environment. "
                "Local Tesseract handles OCR unless OCR_PROVIDER=bhashini is enabled."
            )

        return BhashiniStatusResponse(
            mode=cfg.bhashini_mode,
            live_ready=translation_configured,
            credentials_configured=api_key_set or (user_id_set and ulca_key_set),
            inference_api_key_set=api_key_set,
            user_id_set=user_id_set,
            ulca_api_key_set=ulca_key_set,
            pipeline_id_set=pipeline_id_set,
            pipeline_discovery_configured=discovery_configured,
            ocr_service_id_set=ocr_service_set,
            translation_service_id_set=translation_service_set,
            ocr_provider_selected=cfg.ocr_provider,
            translation_provider_selected=cfg.effective_translation_provider,
            ocr_adapter_implemented=True,
            ocr_live_configured=ocr_configured,
            ocr_live_operational=False,
            translation_live_configured=translation_configured,
            # Operational reachability cannot be verified without authorized live credentials
            translation_live_operational=False,
            live_verified=False,
            inference_url=cfg.bhashini_inference_url,
            pipeline_config_url=cfg.bhashini_pipeline_config_url,
            message=message,
        )

    def _create_client(
        self,
        inference_url: Optional[str] = None,
        inference_api_key: Optional[str] = None,
        auth_header_name: str = "Authorization",
    ) -> BhashiniClient:
        cfg = self._settings
        resolved_key = (
            inference_api_key if inference_api_key is not None else cfg.bhashini_inference_api_key
        ).strip()
        if not resolved_key:
            raise BhashiniClientError(
                "Live BHASHINI translation is not configured yet. Register for developer access "
                "and add BHASHINI_INFERENCE_API_KEY in backend/.env to enable live requests.",
                status_code=503,
            )
        return BhashiniClient(
            inference_url=inference_url or cfg.bhashini_inference_url,
            inference_api_key=resolved_key,
            timeout_seconds=cfg.bhashini_timeout_seconds,
            auth_header_name=auth_header_name,
            allowed_hosts=cfg.bhashini_allowed_hosts,
            max_retries=cfg.bhashini_inference_max_retries,
            extra_secrets=(cfg.bhashini_user_id, cfg.bhashini_ulca_api_key, cfg.bhashini_inference_api_key),
        )

    async def _resolve_translation_target(
        self,
        source_language: str,
        target_language: str,
        force_refresh: bool = False,
    ) -> tuple[BhashiniClient, str, bool]:
        cfg = self._settings
        if self._has_direct_translation_config():
            return (
                self._create_client(),
                cfg.bhashini_translation_service_id.strip(),
                False,
            )

        if self._has_discovery_config():
            discovery = self._get_discovery_client()
            try:
                pipeline = await discovery.get_pipeline_config(
                    pipeline_id=cfg.bhashini_pipeline_id.strip(),
                    tasks=("translation",),
                    force_refresh=force_refresh,
                )
                service = pipeline.resolve_translation_service(source_language, target_language)
            except BhashiniDiscoveryError as exc:
                raise BhashiniClientError(exc.message, status_code=exc.status_code, detail=exc.detail) from exc

            client = self._create_client(
                inference_url=pipeline.callback_url,
                inference_api_key=pipeline.auth_header_value,
                auth_header_name=pipeline.auth_header_name,
            )
            return client, service.service_id, True

        if not cfg.bhashini_inference_api_key.strip():
            raise BhashiniClientError(
                "Live BHASHINI translation is not configured yet. Register for developer access "
                "and add BHASHINI_INFERENCE_API_KEY (or ULCA discovery credentials) in backend/.env.",
                status_code=503,
            )

        raise BhashiniClientError(
            "BHASHINI_TRANSLATION_SERVICE_ID is not configured. Provide it directly or set "
            "BHASHINI_USER_ID, BHASHINI_ULCA_API_KEY, and BHASHINI_PIPELINE_ID for discovery.",
            status_code=503,
        )

    async def _resolve_ocr_target(
        self,
        source_language: str,
        force_refresh: bool = False,
    ) -> tuple[BhashiniClient, str, bool]:
        cfg = self._settings
        if self._has_direct_ocr_config():
            return (
                self._create_client(),
                cfg.bhashini_ocr_service_id.strip(),
                False,
            )

        if self._has_discovery_config():
            discovery = self._get_discovery_client()
            try:
                pipeline = await discovery.get_pipeline_config(
                    pipeline_id=cfg.bhashini_pipeline_id.strip(),
                    tasks=("ocr",),
                    force_refresh=force_refresh,
                )
                service = pipeline.resolve_ocr_service(source_language)
            except BhashiniDiscoveryError as exc:
                raise BhashiniClientError(exc.message, status_code=exc.status_code, detail=exc.detail) from exc

            client = self._create_client(
                inference_url=pipeline.callback_url,
                inference_api_key=pipeline.auth_header_value,
                auth_header_name=pipeline.auth_header_name,
            )
            return client, service.service_id, True

        if not cfg.bhashini_inference_api_key.strip():
            raise BhashiniClientError(
                "Live BHASHINI OCR is not configured yet. Add BHASHINI_INFERENCE_API_KEY and "
                "BHASHINI_OCR_SERVICE_ID (or ULCA discovery credentials) in backend/.env.",
                status_code=503,
            )

        raise BhashiniClientError(
            "BHASHINI_OCR_SERVICE_ID is not configured. Obtain the OCR serviceId from "
            "your BHASHINI pipeline configuration and set it in backend/.env.",
            status_code=503,
        )

    async def translate(self, text: str, source_language: str, target_language: str) -> str:
        """Call live BHASHINI translation service without ever falling back to mock mode."""
        cfg = self._settings
        if cfg.bhashini_mode != "live":
            raise BhashiniClientError(
                "BHASHINI live provider was invoked while BHASHINI_MODE is not 'live'.",
                status_code=503,
            )

        client, service_id, used_discovery = await self._resolve_translation_target(
            source_language=source_language,
            target_language=target_language,
        )
        try:
            return await client.run_translation(
                text=text,
                source_language=source_language,
                target_language=target_language,
                service_id=service_id,
            )
        except BhashiniClientError as exc:
            if used_discovery and exc.detail in ("Upstream HTTP 401", "Upstream HTTP 403"):
                self._get_discovery_client().invalidate(cfg.bhashini_pipeline_id.strip())
                refreshed_client, refreshed_service_id, _ = await self._resolve_translation_target(
                    source_language=source_language,
                    target_language=target_language,
                    force_refresh=True,
                )
                return await refreshed_client.run_translation(
                    text=text,
                    source_language=source_language,
                    target_language=target_language,
                    service_id=refreshed_service_id,
                )
            raise

    async def extract_ocr(self, image_bytes: bytes, source_language: str) -> str:
        """Call live BHASHINI OCR service when explicitly configured."""
        cfg = self._settings
        if cfg.bhashini_mode != "live":
            raise BhashiniClientError(
                "BHASHINI live OCR provider was invoked while BHASHINI_MODE is not 'live'.",
                status_code=503,
            )

        modality = cfg.bhashini_ocr_modality
        supported_for_modality = BHASHINI_OCR_LANGUAGES_BY_MODALITY[modality]
        if source_language not in supported_for_modality:
            raise BhashiniClientError(
                f"Language '{source_language}' is not listed as supported by BHASHINI '{modality}' OCR modality.",
                status_code=422,
            )

        client, service_id, used_discovery = await self._resolve_ocr_target(
            source_language=source_language,
        )
        try:
            return await client.run_ocr(
                image_bytes=image_bytes,
                source_language=source_language,
                service_id=service_id,
                modality=modality,
            )
        except BhashiniClientError as exc:
            if used_discovery and exc.detail in ("Upstream HTTP 401", "Upstream HTTP 403"):
                self._get_discovery_client().invalidate(cfg.bhashini_pipeline_id.strip())
                refreshed_client, refreshed_service_id, _ = await self._resolve_ocr_target(
                    source_language=source_language,
                    force_refresh=True,
                )
                return await refreshed_client.run_ocr(
                    image_bytes=image_bytes,
                    source_language=source_language,
                    service_id=refreshed_service_id,
                    modality=modality,
                )
            raise
