"""Translation service supporting live BHASHINI and explicit mock/demo modes."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from app.core.config import Settings, get_settings
from app.core.languages import LANGUAGE_BY_CODE
from app.integrations.bhashini.provider import BhashiniProvider
from app.models import TranslationResponse

MOCK_DISCLAIMER = (
    "DEMO / SIMULATED OUTPUT: Live BHASHINI translation is not configured yet. "
    "Register for developer access and add your API credentials to enable live translation."
)


class TranslationError(Exception):
    """Structured translation error."""

    def __init__(self, message: str, status_code: int = 400, detail: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail


class TranslationProvider(ABC):
    """Abstract base interface for translation providers."""

    @abstractmethod
    async def translate(self, text: str, source_language: str, target_language: str) -> TranslationResponse:
        """Translate text from source_language to target_language."""


class BhashiniTranslationProvider(TranslationProvider):
    """Live translation provider powered by BHASHINI Dhruva inference API."""

    def __init__(self, bhashini_provider: Optional[BhashiniProvider] = None) -> None:
        self._provider = bhashini_provider or BhashiniProvider()

    async def translate(self, text: str, source_language: str, target_language: str) -> TranslationResponse:
        src_meta = LANGUAGE_BY_CODE[source_language]
        tgt_meta = LANGUAGE_BY_CODE[target_language]

        translated_text = await self._provider.translate(
            text=text,
            source_language=src_meta.code,
            target_language=tgt_meta.code,
        )

        return TranslationResponse(
            status="success",
            translated_text=translated_text,
            source_language=src_meta.code,
            target_language=tgt_meta.code,
            source_language_name=src_meta.name,
            target_language_name=tgt_meta.name,
            provider="BHASHINI Dhruva API (Live)",
            mode="live",
            is_simulated=False,
            disclaimer=None,
        )


class MockTranslationProvider(TranslationProvider):
    """Explicit demo/testing provider that clearly labels simulated output."""

    async def translate(self, text: str, source_language: str, target_language: str) -> TranslationResponse:
        src_meta = LANGUAGE_BY_CODE[source_language]
        tgt_meta = LANGUAGE_BY_CODE[target_language]

        simulated_output = (
            f"[DEMO / SIMULATED — NOT LIVE BHASHINI TRANSLATION]\n"
            f"[{src_meta.name} ({src_meta.code}) → {tgt_meta.name} ({tgt_meta.code})]\n\n"
            f"{text}"
        )

        return TranslationResponse(
            status="success",
            translated_text=simulated_output,
            source_language=src_meta.code,
            target_language=tgt_meta.code,
            source_language_name=src_meta.name,
            target_language_name=tgt_meta.name,
            provider="IndicLens Demo Simulator (Mock Mode)",
            mode="mock",
            is_simulated=True,
            disclaimer=MOCK_DISCLAIMER,
        )


async def translate_text(
    text: str,
    source_language: str,
    target_language: str,
    settings: Optional[Settings] = None,
) -> TranslationResponse:
    """Validate translation request and dispatch strictly by configured mode."""
    cfg = settings or get_settings()
    cleaned_text = text.strip()
    if not cleaned_text:
        raise TranslationError("Input text cannot be empty.", status_code=400)

    src_code = source_language.strip().lower()
    tgt_code = target_language.strip().lower()

    if src_code not in LANGUAGE_BY_CODE:
        raise TranslationError(f"Unsupported source language '{source_language}'.", status_code=400)
    if tgt_code not in LANGUAGE_BY_CODE:
        raise TranslationError(f"Unsupported target language '{target_language}'.", status_code=400)
    if src_code == tgt_code:
        raise TranslationError(
            "Source and target languages must be different. Select a different target language to translate.",
            status_code=400,
        )

    selected_provider = cfg.effective_translation_provider
    if selected_provider == "bhashini":
        if len(cleaned_text) > cfg.bhashini_max_text_chars:
            raise TranslationError(
                f"Input text ({len(cleaned_text)} characters) exceeds the BHASHINI live gateway limit of "
                f"{cfg.bhashini_max_text_chars} characters. Split the text into smaller segments.",
                status_code=413,
            )
        provider: TranslationProvider = BhashiniTranslationProvider(BhashiniProvider(cfg))
    else:
        provider = MockTranslationProvider()

    # Never silently fall back from live to mock on failure
    return await provider.translate(cleaned_text, src_code, tgt_code)
