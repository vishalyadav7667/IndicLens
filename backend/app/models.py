"""Pydantic response and request models for IndicLens API."""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok"]
    app: str
    environment: str
    tesseract_installed: bool
    bhashini_mode: Literal["mock", "live"]


class OCRResponse(BaseModel):
    status: Literal["success"]
    extracted_text: str
    raw_extracted_text: str
    normalization_applied: bool = False
    provider: str
    mode: Literal["local", "live", "mock"]
    source_language: str
    language_name: str
    tesseract_lang: Optional[str] = None
    character_count: int
    image_width: int
    image_height: int
    warning: Optional[str] = None


class TranslationRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=50000, description="Text to translate")
    source_language: str = Field(..., min_length=2, max_length=10)
    target_language: str = Field(..., min_length=2, max_length=10)


class TranslationResponse(BaseModel):
    status: Literal["success"]
    translated_text: str
    source_language: str
    target_language: str
    source_language_name: str
    target_language_name: str
    provider: str
    mode: Literal["live", "mock"]
    is_simulated: bool
    disclaimer: Optional[str] = None


class LanguageCapability(BaseModel):
    code: str
    name: str
    native_name: str
    tesseract_code: str
    local_ocr_installed: bool
    bhashini_live_ocr_configured: bool
    bhashini_live_ocr_operational: bool = False
    bhashini_live_translation_configured: bool
    demo_translation_available: bool


class LocalOCRRuntimeStatus(BaseModel):
    tesseract_installed: bool
    tesseract_path: Optional[str] = None
    tesseract_version: Optional[str] = None
    installed_tesseract_langs: List[str] = Field(default_factory=list)
    windows_install_instructions: str
    indic_tessdata_instructions: str


class LanguagesResponse(BaseModel):
    languages: List[LanguageCapability]
    local_ocr: LocalOCRRuntimeStatus
    bhashini_mode: Literal["mock", "live"]
    bhashini_live_ready: bool
    bhashini_ocr_live_operational: bool = False
    capability_note: str


class BhashiniStatusResponse(BaseModel):
    mode: Literal["mock", "live"]
    live_ready: bool
    credentials_configured: bool
    inference_api_key_set: bool
    user_id_set: bool
    ulca_api_key_set: bool
    pipeline_id_set: bool = False
    pipeline_discovery_configured: bool = False
    ocr_service_id_set: bool
    translation_service_id_set: bool
    ocr_provider_selected: Literal["local", "bhashini"] = "local"
    translation_provider_selected: Literal["mock", "bhashini"] = "mock"
    ocr_adapter_implemented: bool = True
    ocr_live_configured: bool = False
    ocr_live_operational: bool = False
    translation_live_configured: bool = False
    translation_live_operational: bool = False
    live_verified: bool = False
    inference_url: str
    pipeline_config_url: str = "https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline"
    message: str
    developer_portal_url: str = "https://bhashini-developer-portal.bhashini.co.in/docs/get-started"
