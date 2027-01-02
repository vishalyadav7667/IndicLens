"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List, Literal, Optional, Set

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings for IndicLens backend services."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="IndicLens", alias="APP_NAME")
    app_env: str = Field(default="development", alias="APP_ENV")
    cors_origins_raw: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000",
        alias="CORS_ORIGINS",
    )
    max_upload_size_mb: int = Field(default=10, alias="MAX_UPLOAD_SIZE_MB", ge=1, le=50)
    max_multipart_overhead_bytes: int = Field(
        default=262_144,
        alias="MAX_MULTIPART_OVERHEAD_BYTES",
        ge=16_384,
    )
    max_json_body_bytes: int = Field(
        default=262_144,
        alias="MAX_JSON_BODY_BYTES",
        ge=4_096,
    )
    max_image_pixels: int = Field(default=25_000_000, alias="MAX_IMAGE_PIXELS", ge=1)
    max_image_dimension: int = Field(default=10_000, alias="MAX_IMAGE_DIMENSION", ge=1)

    # Local Tesseract OCR
    tesseract_cmd: str = Field(default="", alias="TESSERACT_CMD")
    ocr_timeout_seconds: float = Field(default=30.0, alias="OCR_TIMEOUT_SECONDS", gt=0)
    ocr_max_concurrency: int = Field(default=4, alias="OCR_MAX_CONCURRENCY", ge=1, le=32)
    ocr_queue_timeout_seconds: float = Field(default=10.0, alias="OCR_QUEUE_TIMEOUT_SECONDS", ge=0.1)

    # Rate limiting & proxy trust
    rate_limit_enabled: bool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    rate_limit_window_seconds: int = Field(default=60, alias="RATE_LIMIT_WINDOW_SECONDS", ge=1)
    rate_limit_ocr_requests: int = Field(default=30, alias="RATE_LIMIT_OCR_REQUESTS", ge=1)
    rate_limit_translate_requests: int = Field(
        default=60,
        alias="RATE_LIMIT_TRANSLATE_REQUESTS",
        ge=1,
    )
    rate_limit_general_requests: int = Field(default=120, alias="RATE_LIMIT_GENERAL_REQUESTS", ge=1)
    trust_proxy_headers: bool = Field(default=False, alias="TRUST_PROXY_HEADERS")
    trusted_proxy_ips_raw: str = Field(default="", alias="TRUSTED_PROXY_IPS")
    enable_api_docs: Optional[bool] = Field(default=None, alias="ENABLE_API_DOCS")

    # BHASHINI integration
    bhashini_mode: Literal["mock", "live"] = Field(default="mock", alias="BHASHINI_MODE")
    bhashini_inference_url: str = Field(
        default="https://dhruva-api.bhashini.gov.in/services/inference/pipeline",
        alias="BHASHINI_INFERENCE_URL",
    )
    bhashini_inference_api_key: str = Field(default="", alias="BHASHINI_INFERENCE_API_KEY")
    bhashini_user_id: str = Field(default="", alias="BHASHINI_USER_ID")
    bhashini_ulca_api_key: str = Field(default="", alias="BHASHINI_ULCA_API_KEY")
    bhashini_ocr_service_id: str = Field(default="", alias="BHASHINI_OCR_SERVICE_ID")
    bhashini_translation_service_id: str = Field(
        default="", alias="BHASHINI_TRANSLATION_SERVICE_ID"
    )
    bhashini_timeout_seconds: float = Field(default=30.0, alias="BHASHINI_TIMEOUT_SECONDS")

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def api_docs_enabled(self) -> bool:
        if self.enable_api_docs is not None:
            return self.enable_api_docs
        return not self.is_production

    @property
    def cors_origins(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins_raw.split(",") if origin.strip()]

    @property
    def trusted_proxy_ips(self) -> Set[str]:
        return {ip.strip() for ip in self.trusted_proxy_ips_raw.split(",") if ip.strip()}

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def max_ocr_request_bytes(self) -> int:
        return self.max_upload_size_bytes + self.max_multipart_overhead_bytes

    @model_validator(mode="after")
    def _validate_production_safety(self) -> "Settings":
        """Fail fast on unsafe production settings."""
        if not self.is_production:
            return self

        if "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS cannot contain wildcard '*' when APP_ENV=production.")

        if self.trust_proxy_headers:
            trusted = self.trusted_proxy_ips
            if not trusted:
                raise ValueError(
                    "TRUST_PROXY_HEADERS=true requires explicit TRUSTED_PROXY_IPS when APP_ENV=production."
                )
            unsafe_entries = {"*", "0.0.0.0/0", "::/0"}
            if trusted & unsafe_entries:
                raise ValueError(
                    "TRUSTED_PROXY_IPS cannot trust wildcard or universal CIDRs in production."
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
