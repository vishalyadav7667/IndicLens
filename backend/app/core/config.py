"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List, Literal

from pydantic import Field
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
    max_upload_size_mb: int = Field(default=10, alias="MAX_UPLOAD_SIZE_MB")
    max_image_pixels: int = Field(default=25_000_000, alias="MAX_IMAGE_PIXELS")
    max_image_dimension: int = Field(default=10_000, alias="MAX_IMAGE_DIMENSION")

    # Local Tesseract OCR
    tesseract_cmd: str = Field(default="", alias="TESSERACT_CMD")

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
    def cors_origins(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins_raw.split(",") if origin.strip()]

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
