"""FastAPI entrypoint for IndicLens backend."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.ocr import router as ocr_router
from app.api.translation import router as translation_router
from app.core.config import get_settings
from app.models import HealthResponse
from app.services.ocr_service import get_tesseract_runtime_status

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

settings = get_settings()

app = FastAPI(
    title="IndicLens API",
    description="Multilingual Document OCR & BHASHINI Translation MVP",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(ocr_router)
app.include_router(translation_router)


@app.get("/api/health", response_model=HealthResponse, tags=["Health"])
async def health_check() -> HealthResponse:
    """Return application health and runtime OCR/integration status."""
    cfg = get_settings()
    runtime = get_tesseract_runtime_status(cfg)
    return HealthResponse(
        status="ok",
        app=cfg.app_name,
        environment=cfg.app_env,
        tesseract_installed=runtime.tesseract_installed,
        bhashini_mode=cfg.bhashini_mode,
    )
