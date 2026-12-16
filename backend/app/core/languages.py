"""Language registry and Tesseract/BHASHINI code mappings."""

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class LanguageMeta:
    code: str
    name: str
    native_name: str
    tesseract_code: str


SUPPORTED_LANGUAGE_CATALOG: List[LanguageMeta] = [
    LanguageMeta(code="en", name="English", native_name="English", tesseract_code="eng"),
    LanguageMeta(code="hi", name="Hindi", native_name="हिन्दी", tesseract_code="hin"),
    LanguageMeta(code="bn", name="Bengali", native_name="বাংলা", tesseract_code="ben"),
    LanguageMeta(code="ta", name="Tamil", native_name="தமிழ்", tesseract_code="tam"),
    LanguageMeta(code="te", name="Telugu", native_name="తెలుగు", tesseract_code="tel"),
    LanguageMeta(code="mr", name="Marathi", native_name="मराठी", tesseract_code="mar"),
    LanguageMeta(code="gu", name="Gujarati", native_name="ગુજરાતી", tesseract_code="guj"),
    LanguageMeta(code="kn", name="Kannada", native_name="ಕನ್ನಡ", tesseract_code="kan"),
    LanguageMeta(code="ml", name="Malayalam", native_name="മലയാളം", tesseract_code="mal"),
    LanguageMeta(code="pa", name="Punjabi", native_name="ਪੰਜਾਬੀ", tesseract_code="pan"),
    LanguageMeta(code="or", name="Odia", native_name="ଓଡ଼ିଆ", tesseract_code="ori"),
    LanguageMeta(code="as", name="Assamese", native_name="অসমীয়া", tesseract_code="asm"),
    LanguageMeta(code="ur", name="Urdu", native_name="اردو", tesseract_code="urd"),
]

LANGUAGE_BY_CODE: Dict[str, LanguageMeta] = {lang.code: lang for lang in SUPPORTED_LANGUAGE_CATALOG}
LANGUAGE_BY_TESSERACT: Dict[str, LanguageMeta] = {
    lang.tesseract_code: lang for lang in SUPPORTED_LANGUAGE_CATALOG
}
