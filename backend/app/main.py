"""FastAPI entrypoint for IndicLens backend."""

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.ocr import router as ocr_router
from app.api.translation import router as translation_router
from app.core.config import get_settings
from app.core.security import (
    RateLimitMiddleware,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
    SlidingWindowRateLimiter,
)
from app.models import HealthResponse
from app.services.ocr_service import get_tesseract_runtime_status

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

settings = get_settings()

if settings.is_production and "*" in settings.cors_origins:
    logger.warning("Wildcard '*' in CORS_ORIGINS is discouraged in production environments.")

app = FastAPI(
    title="IndicLens API",
    description="Multilingual Document OCR & BHASHINI Translation MVP",
    version="0.1.0",
    docs_url="/docs" if settings.api_docs_enabled else None,
    redoc_url="/redoc" if settings.api_docs_enabled else None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
)

rate_limiter = SlidingWindowRateLimiter()
app.state.rate_limiter = rate_limiter

# Middleware execution order on requests: CORS -> SecurityHeaders -> RateLimit -> RequestSizeLimit -> app
app.add_middleware(RequestSizeLimitMiddleware, settings_provider=get_settings)
app.add_middleware(RateLimitMiddleware, limiter=rate_limiter, settings_provider=get_settings)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return structured error without leaking document text, secrets, or tracebacks."""
    logger.error("Unhandled error on %s %s: %s", request.method, request.url.path, type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"detail": {"message": "Internal server error."}},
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
