export type IntegrationMode = "mock" | "live";

export interface HealthResponse {
  status: "ok";
  app: string;
  environment: string;
  tesseract_installed: boolean;
  bhashini_mode: IntegrationMode;
}

export interface LanguageCapability {
  code: string;
  name: string;
  native_name: string;
  tesseract_code: string;
  local_ocr_installed: boolean;
  bhashini_live_ocr_configured: boolean;
  bhashini_live_ocr_operational?: boolean;
  bhashini_live_translation_configured: boolean;
  demo_translation_available: boolean;
}

export interface LocalOCRRuntimeStatus {
  tesseract_installed: boolean;
  tesseract_path: string | null;
  tesseract_version: string | null;
  installed_tesseract_langs: string[];
  windows_install_instructions: string;
  indic_tessdata_instructions: string;
}

export interface LanguagesResponse {
  languages: LanguageCapability[];
  local_ocr: LocalOCRRuntimeStatus;
  bhashini_mode: IntegrationMode;
  bhashini_live_ready: boolean;
  bhashini_ocr_live_operational?: boolean;
  capability_note: string;
}

export interface BhashiniStatusResponse {
  mode: IntegrationMode;
  live_ready: boolean;
  credentials_configured: boolean;
  inference_api_key_set: boolean;
  user_id_set: boolean;
  ulca_api_key_set: boolean;
  pipeline_id_set?: boolean;
  pipeline_discovery_configured?: boolean;
  ocr_service_id_set: boolean;
  translation_service_id_set: boolean;
  ocr_provider_selected?: "local" | "bhashini";
  translation_provider_selected?: IntegrationMode | "bhashini";
  ocr_adapter_implemented?: boolean;
  ocr_live_configured?: boolean;
  ocr_live_operational?: boolean;
  translation_live_configured?: boolean;
  translation_live_operational?: boolean;
  live_verified?: boolean;
  inference_url: string;
  pipeline_config_url?: string;
  message: string;
  developer_portal_url: string;
}

export interface OCRResponse {
  status: "success";
  extracted_text: string;
  raw_extracted_text: string;
  normalization_applied: boolean;
  provider: string;
  mode: "local" | "live" | "mock";
  source_language: string;
  language_name: string;
  tesseract_lang: string | null;
  character_count: number;
  image_width: number;
  image_height: number;
  warning: string | null;
}

export interface TranslationRequest {
  text: string;
  source_language: string;
  target_language: string;
}

export interface TranslationResponse {
  status: "success";
  translated_text: string;
  source_language: string;
  target_language: string;
  source_language_name: string;
  target_language_name: string;
  provider: string;
  mode: IntegrationMode;
  is_simulated: boolean;
  disclaimer: string | null;
}

export interface ApiErrorDetail {
  message: string;
  detail?: string;
}
