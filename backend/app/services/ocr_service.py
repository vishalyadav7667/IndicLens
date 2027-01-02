"""Local OCR service powered by Pillow and Tesseract OCR (pytesseract)."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import pytesseract
from PIL import Image, ImageEnhance, ImageOps, UnidentifiedImageError

_TESSERACT_CMD_LOCK = threading.Lock()

from app.core.config import Settings, get_settings
from app.core.languages import LANGUAGE_BY_CODE
from app.models import LocalOCRRuntimeStatus, OCRResponse

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG"}
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/jpg", "image/png"}

WINDOWS_TESSERACT_CANDIDATES = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
]

WINDOWS_INSTALL_INSTRUCTIONS = (
    "Tesseract OCR executable was not found on this machine. "
    "Install it on Windows using the UB-Mannheim installer "
    "(https://github.com/UB-Mannheim/tesseract/wiki) or run "
    "'winget install --id UB-Mannheim.TesseractOCR', select the Indian language "
    "data packs you need during setup, and ensure Tesseract-OCR is on PATH "
    "(or set TESSERACT_CMD in backend/.env)."
)

INDIC_TESSDATA_INSTRUCTIONS = (
    "To add Indic language OCR packs on Windows: download the corresponding "
    "<lang>.traineddata file (e.g. hin.traineddata, tam.traineddata, ben.traineddata) "
    "from https://github.com/tesseract-ocr/tessdata_fast and copy it into "
    "C:\\Program Files\\Tesseract-OCR\\tessdata\\."
)


class OCRError(Exception):
    """Structured OCR error with HTTP status code and remediation details."""

    def __init__(self, message: str, status_code: int = 400, detail: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail


@dataclass
class ImageValidationResult:
    image: Image.Image
    width: int
    height: int
    image_format: str


def find_tesseract_executable(settings: Settings) -> Optional[str]:
    """Locate the Tesseract executable without assuming it is installed."""
    if settings.tesseract_cmd:
        configured = Path(settings.tesseract_cmd.strip())
        if configured.is_file():
            return str(configured)

    on_path = shutil.which("tesseract")
    if on_path:
        return on_path

    candidates = list(WINDOWS_TESSERACT_CANDIDATES)
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(str(Path(local_app_data) / "Programs" / "Tesseract-OCR" / "tesseract.exe"))

    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate

    return None


def get_tesseract_runtime_status(settings: Optional[Settings] = None) -> LocalOCRRuntimeStatus:
    """Inspect whether Tesseract is installed and which language packs are available."""
    cfg = settings or get_settings()
    exe_path = find_tesseract_executable(cfg)

    if not exe_path:
        return LocalOCRRuntimeStatus(
            tesseract_installed=False,
            tesseract_path=None,
            tesseract_version=None,
            installed_tesseract_langs=[],
            windows_install_instructions=WINDOWS_INSTALL_INSTRUCTIONS,
            indic_tessdata_instructions=INDIC_TESSDATA_INSTRUCTIONS,
        )

    if pytesseract.pytesseract.tesseract_cmd != exe_path:
        pytesseract.pytesseract.tesseract_cmd = exe_path
    version_str: Optional[str] = None
    installed_langs: List[str] = []

    try:
        version_obj = pytesseract.get_tesseract_version()
        version_str = str(version_obj)
    except Exception:
        version_str = None

    try:
        raw_langs = pytesseract.get_languages(config="")
        installed_langs = sorted({lang.strip() for lang in raw_langs if lang and lang != "osd"})
    except Exception:
        # Fallback to direct CLI call if pytesseract helper fails
        try:
            proc = subprocess.run(
                [exe_path, "--list-langs"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
            installed_langs = sorted(
                {line for line in lines if not line.lower().startswith("list of") and line != "osd"}
            )
        except Exception:
            installed_langs = []

    return LocalOCRRuntimeStatus(
        tesseract_installed=True,
        tesseract_path=exe_path,
        tesseract_version=version_str,
        installed_tesseract_langs=installed_langs,
        windows_install_instructions=WINDOWS_INSTALL_INSTRUCTIONS,
        indic_tessdata_instructions=INDIC_TESSDATA_INSTRUCTIONS,
    )


def validate_and_load_image(
    file_bytes: bytes,
    filename: Optional[str],
    content_type: Optional[str],
    max_size_bytes: int,
    max_image_pixels: int = 25_000_000,
    max_image_dimension: int = 10_000,
) -> ImageValidationResult:
    """Validate uploaded image size, extension, MIME type, dimensions, and actual image header."""
    if not file_bytes:
        raise OCRError("Uploaded file is empty.", status_code=400)

    if len(file_bytes) > max_size_bytes:
        max_mb = max_size_bytes // (1024 * 1024)
        raise OCRError(
            f"File exceeds the maximum allowed size of {max_mb} MB.",
            status_code=413,
        )

    ext = Path(filename or "").suffix.lower()
    if ext and ext not in ALLOWED_EXTENSIONS:
        raise OCRError(
            "Unsupported file extension. Only JPG, JPEG, and PNG images are accepted.",
            status_code=400,
        )

    if content_type and content_type.lower() not in ALLOWED_CONTENT_TYPES:
        # Allow octet-stream only if the actual image bytes validate below; reject clear non-images
        if content_type.lower() != "application/octet-stream":
            raise OCRError(
                f"Unsupported content type '{content_type}'. Upload a JPG, JPEG, or PNG image.",
                status_code=400,
            )

    try:
        with Image.open(io.BytesIO(file_bytes)) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                raise OCRError("Image has invalid dimensions.", status_code=400)
            if width > max_image_dimension or height > max_image_dimension:
                raise OCRError(
                    f"Image dimensions ({width}x{height}) exceed the maximum allowed dimension of {max_image_dimension}px.",
                    status_code=400,
                )
            if width * height > max_image_pixels:
                raise OCRError(
                    f"Image resolution ({width * height:,} pixels) exceeds the maximum allowed limit of {max_image_pixels:,} pixels.",
                    status_code=400,
                )
            img.verify()
        with Image.open(io.BytesIO(file_bytes)) as img:
            detected_format = (img.format or "").upper()
            if detected_format not in ALLOWED_PIL_FORMATS:
                raise OCRError(
                    f"Unsupported image format '{detected_format or 'unknown'}'. Only JPEG and PNG are supported.",
                    status_code=400,
                )
            loaded = img.copy()
            width, height = loaded.size
    except OCRError:
        raise
    except Image.DecompressionBombError as exc:
        raise OCRError(
            "Image exceeds safe pixel-decompression limits and was rejected.",
            status_code=400,
            detail=str(exc),
        ) from exc
    except (UnidentifiedImageError, OSError) as exc:
        raise OCRError(
            "Invalid or corrupted image file. Please upload a valid JPG, JPEG, or PNG image.",
            status_code=400,
            detail=str(exc),
        ) from exc

    return ImageValidationResult(
        image=loaded,
        width=width,
        height=height,
        image_format=detected_format,
    )


def preprocess_image_for_ocr(image: Image.Image) -> Image.Image:
    """Normalize orientation, flatten transparency, convert to grayscale, and enhance contrast."""
    oriented = ImageOps.exif_transpose(image)

    if oriented.mode in ("RGBA", "LA") or (oriented.mode == "P" and "transparency" in oriented.info):
        rgba = oriented.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])
        rgb_image = background
    elif oriented.mode != "RGB":
        rgb_image = oriented.convert("RGB")
    else:
        rgb_image = oriented

    grayscale = ImageOps.grayscale(rgb_image)
    contrasted = ImageOps.autocontrast(grayscale, cutoff=1)
    enhanced = ImageEnhance.Contrast(contrasted).enhance(1.25)

    # Upscale small images slightly so Tesseract preserves character detail
    width, height = enhanced.size
    if width < 1000 and height < 1000:
        scale = 2
        enhanced = enhanced.resize((width * scale, height * scale), Image.Resampling.LANCZOS)
    elif min(width, height) < 500 and max(width, height) < 2500:
        # Wide, short-height notice banners (e.g., 1460x360) also have small line height;
        # a mild 1.5x upscale improves Indic character separation without over-smoothing.
        enhanced = enhanced.resize(
            (int(round(width * 1.5)), int(round(height * 1.5))),
            Image.Resampling.LANCZOS,
        )

    return enhanced


_ZERO_WIDTH_SPURIOUS_RE = re.compile(r"[\u200b\ufeff]")
_DUPLICATE_ZWNJ_RE = re.compile(r"\u200c{2,}")


def _is_word_char(ch: str) -> bool:
    """Return True if ch is a Unicode letter or combining mark (script joining context)."""
    cat = unicodedata.category(ch)
    return cat.startswith(("L", "M"))


def normalize_ocr_text(raw_text: str, language_code: str = "") -> str:
    """Apply safe Unicode normalization to OCR output without altering real words.

    - Canonicalizes combining sequences with Unicode NFC.
    - Removes always-spurious zero-width space (U+200B) and BOM (U+FEFF).
    - Collapses repeated U+200C sequences.
    - Strips U+200C (ZWNJ) only at word boundaries (where it is not between two
      letters/combining marks), removing trailing pulli+ZWNJ artifacts emitted by
      Tesseract's Tamil LSTM model while preserving valid intra-word ZWNJ/ZWJ
      sequences across Indic scripts.
    """
    text = unicodedata.normalize("NFC", raw_text.strip())
    text = _ZERO_WIDTH_SPURIOUS_RE.sub("", text)
    text = _DUPLICATE_ZWNJ_RE.sub("\u200c", text)

    if "\u200c" not in text:
        return text

    chars = list(text)
    kept: List[str] = []
    total = len(chars)
    for idx, ch in enumerate(chars):
        if ch == "\u200c":
            prev_ch = chars[idx - 1] if idx > 0 else ""
            next_ch = chars[idx + 1] if idx + 1 < total else ""
            # ZWNJ only has orthographic function between two script letters/marks
            if not (prev_ch and next_ch and _is_word_char(prev_ch) and _is_word_char(next_ch)):
                continue
            # In Tamil, ZWNJ after pulli before anything other than 'ஷ'/'ர' has no ligature to break
            if language_code == "ta" and prev_ch == "\u0bcd" and next_ch not in ("\u0bb7", "\u0bb0"):
                continue
        kept.append(ch)

    return "".join(kept).strip()


def extract_text_local(
    file_bytes: bytes,
    filename: Optional[str],
    content_type: Optional[str],
    source_language: str,
    settings: Optional[Settings] = None,
) -> OCRResponse:
    """Run local Tesseract OCR on an in-memory image upload."""
    cfg = settings or get_settings()

    lang_code = source_language.strip().lower()
    lang_meta = LANGUAGE_BY_CODE.get(lang_code)
    if not lang_meta:
        raise OCRError(
            f"Unsupported source language code '{source_language}'.",
            status_code=400,
        )

    validated = validate_and_load_image(
        file_bytes=file_bytes,
        filename=filename,
        content_type=content_type,
        max_size_bytes=cfg.max_upload_size_bytes,
        max_image_pixels=cfg.max_image_pixels,
        max_image_dimension=cfg.max_image_dimension,
    )

    runtime = get_tesseract_runtime_status(cfg)
    if not runtime.tesseract_installed or not runtime.tesseract_path:
        raise OCRError(
            "Local OCR is unavailable because Tesseract OCR is not installed.",
            status_code=503,
            detail=runtime.windows_install_instructions,
        )

    if lang_meta.tesseract_code not in runtime.installed_tesseract_langs:
        installed_display = ", ".join(runtime.installed_tesseract_langs) or "none"
        raise OCRError(
            f"Tesseract language pack '{lang_meta.tesseract_code}' ({lang_meta.name}) is not installed.",
            status_code=422,
            detail=(
                f"Installed Tesseract language packs: {installed_display}. "
                f"{INDIC_TESSDATA_INSTRUCTIONS}"
            ),
        )

    with _TESSERACT_CMD_LOCK:
        if pytesseract.pytesseract.tesseract_cmd != runtime.tesseract_path:
            pytesseract.pytesseract.tesseract_cmd = runtime.tesseract_path

    processed = preprocess_image_for_ocr(validated.image)

    try:
        raw_text = pytesseract.image_to_string(
            processed,
            lang=lang_meta.tesseract_code,
            timeout=cfg.ocr_timeout_seconds,
        )
    except pytesseract.TesseractNotFoundError as exc:
        raise OCRError(
            "Local OCR failed: Tesseract executable could not be executed.",
            status_code=503,
            detail=WINDOWS_INSTALL_INSTRUCTIONS,
        ) from exc
    except RuntimeError as exc:
        if "timeout" in str(exc).lower():
            raise OCRError(
                f"Tesseract OCR timed out after {cfg.ocr_timeout_seconds:.0f}s.",
                status_code=504,
                detail="Try uploading a smaller or simpler document image.",
            ) from exc
        raise OCRError(
            f"Tesseract OCR failed while processing the image for language '{lang_meta.name}'.",
            status_code=500,
            detail=str(exc),
        ) from exc
    except pytesseract.TesseractError as exc:
        raise OCRError(
            f"Tesseract OCR failed while processing the image for language '{lang_meta.name}'.",
            status_code=500,
            detail=str(exc),
        ) from exc
    finally:
        validated.image.close()
        processed.close()

    raw_extracted_text = raw_text.strip()
    extracted_text = normalize_ocr_text(raw_extracted_text, language_code=lang_code)
    normalization_applied = extracted_text != raw_extracted_text

    warning: Optional[str] = None
    if not extracted_text:
        warning = (
            "OCR completed, but no readable text was detected in this image for "
            f"{lang_meta.name}. Try a clearer image or verify the source language."
        )

    return OCRResponse(
        status="success",
        extracted_text=extracted_text,
        raw_extracted_text=raw_extracted_text,
        normalization_applied=normalization_applied,
        provider="Tesseract OCR (Local)",
        mode="local",
        source_language=lang_meta.code,
        language_name=lang_meta.name,
        tesseract_lang=lang_meta.tesseract_code,
        character_count=len(extracted_text),
        image_width=validated.width,
        image_height=validated.height,
        warning=warning,
    )
