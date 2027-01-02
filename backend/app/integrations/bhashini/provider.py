"""Provider adapter managing BHASHINI live readiness and pipeline calls."""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.integrations.bhashini.client import BhashiniClient, BhashiniClientError
from app.models import BhashiniStatusResponse


class BhashiniProvider:
    """Adapter around BHASHINI Dhruva API with explicit configuration validation."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def get_status(self) -> BhashiniStatusResponse:
        """Return non-secret integration status for BHASHINI."""
        cfg = self._settings
        api_key_set = bool(cfg.bhashini_inference_api_key.strip())
        user_id_set = bool(cfg.bhashini_user_id.strip())
        ulca_key_set = bool(cfg.bhashini_ulca_api_key.strip())
        ocr_service_set = bool(cfg.bhashini_ocr_service_id.strip())
        translation_service_set = bool(cfg.bhashini_translation_service_id.strip())

        live_ready = (
            cfg.bhashini_mode == "live"
            and api_key_set
            and translation_service_set
        )

        if cfg.bhashini_mode == "mock":
            message = (
                "Running in explicit DEMO / MOCK mode (BHASHINI_MODE=mock). "
                "Live BHASHINI translation is not configured yet. Register for developer access "
                "and add your API credentials to enable live translation."
            )
        elif not api_key_set:
            message = (
                "BHASHINI_MODE is set to 'live', but BHASHINI_INFERENCE_API_KEY is missing. "
                "Live requests will fail until valid credentials are provided."
            )
        elif not translation_service_set:
            message = (
                "BHASHINI credentials detected, but BHASHINI_TRANSLATION_SERVICE_ID is not set. "
                "Configure the serviceId from your BHASHINI pipeline configuration."
            )
        else:
            message = (
                "BHASHINI live translation credentials and serviceId are configured "
                "(upstream availability is verified per request, not probed by status check). "
                "Local Tesseract handles OCR until BHASHINI OCR routing is enabled."
            )

        return BhashiniStatusResponse(
            mode=cfg.bhashini_mode,
            live_ready=live_ready,
            credentials_configured=api_key_set,
            inference_api_key_set=api_key_set,
            user_id_set=user_id_set,
            ulca_api_key_set=ulca_key_set,
            ocr_service_id_set=ocr_service_set,
            translation_service_id_set=translation_service_set,
            ocr_adapter_implemented=True,
            ocr_live_operational=False,
            translation_live_configured=live_ready,
            # Upstream endpoint reachability is not probed at status-check time
            translation_live_operational=False,
            inference_url=cfg.bhashini_inference_url,
            message=message,
        )

    def _create_client(self) -> BhashiniClient:
        cfg = self._settings
        if not cfg.bhashini_inference_api_key.strip():
            raise BhashiniClientError(
                "Live BHASHINI translation is not configured yet. Register for developer access "
                "and add BHASHINI_INFERENCE_API_KEY in backend/.env to enable live requests.",
                status_code=503,
            )
        return BhashiniClient(
            inference_url=cfg.bhashini_inference_url,
            inference_api_key=cfg.bhashini_inference_api_key.strip(),
            timeout_seconds=cfg.bhashini_timeout_seconds,
        )

    async def translate(self, text: str, source_language: str, target_language: str) -> str:
        """Call live BHASHINI translation service without ever falling back to mock mode."""
        cfg = self._settings
        if cfg.bhashini_mode != "live":
            raise BhashiniClientError(
                "BHASHINI live provider was invoked while BHASHINI_MODE is not 'live'.",
                status_code=503,
            )

        service_id = cfg.bhashini_translation_service_id.strip()
        if not service_id:
            raise BhashiniClientError(
                "BHASHINI_TRANSLATION_SERVICE_ID is not configured. Obtain the serviceId from "
                "your BHASHINI pipeline configuration and set it in backend/.env.",
                status_code=503,
            )

        client = self._create_client()
        return await client.run_translation(
            text=text,
            source_language=source_language,
            target_language=target_language,
            service_id=service_id,
        )

    async def extract_ocr(self, image_bytes: bytes, source_language: str) -> str:
        """Call live BHASHINI OCR service when explicitly configured."""
        cfg = self._settings
        if cfg.bhashini_mode != "live":
            raise BhashiniClientError(
                "BHASHINI live OCR provider was invoked while BHASHINI_MODE is not 'live'.",
                status_code=503,
            )

        service_id = cfg.bhashini_ocr_service_id.strip()
        if not service_id:
            raise BhashiniClientError(
                "BHASHINI_OCR_SERVICE_ID is not configured. Obtain the OCR serviceId from "
                "your BHASHINI pipeline configuration and set it in backend/.env.",
                status_code=503,
            )

        client = self._create_client()
        return await client.run_ocr(
            image_bytes=image_bytes,
            source_language=source_language,
            service_id=service_id,
        )
