"""Security and validation helpers for BHASHINI ULCA discovery and Dhruva inference."""

from __future__ import annotations

import ipaddress
import random
import re
from typing import Iterable, Optional, Set
from urllib.parse import urlsplit

ALLOWED_AUTH_HEADER_NAMES = frozenset({"authorization", "x-api-key", "x-auth-token"})
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")
_HTML_SNIPPET_RE = re.compile(r"<!doctype\s+html|<html\b", re.IGNORECASE)


class BhashiniSecurityError(ValueError):
    """Raised when an endpoint URL or auth header violates BHASHINI trust policy."""


def _validate_allowlist_entries(allowed_hosts: Set[str]) -> Set[str]:
    normalized: Set[str] = set()
    for raw in allowed_hosts:
        entry = (raw or "").strip().lower()
        if not entry:
            continue
        if "*" in entry or "/" in entry or ":" in entry or any(ch.isspace() for ch in entry):
            raise BhashiniSecurityError(
                f"BHASHINI_ALLOWED_HOSTS contains unsafe or malformed entry '{entry}'."
            )
        if entry.endswith(".") or ".." in entry:
            raise BhashiniSecurityError(
                f"BHASHINI_ALLOWED_HOSTS contains invalid hostname '{entry}'."
            )
        try:
            ipaddress.ip_address(entry)
            raise BhashiniSecurityError(
                f"BHASHINI_ALLOWED_HOSTS cannot permit raw IP addresses ('{entry}')."
            )
        except ValueError:
            pass
        normalized.add(entry)

    if not normalized:
        raise BhashiniSecurityError("BHASHINI_ALLOWED_HOSTS cannot be empty.")
    return normalized


def validate_bhashini_endpoint_url(
    url: str,
    allowed_hosts: Set[str],
    label: str = "endpoint",
) -> str:
    """Validate that a BHASHINI endpoint uses HTTPS, standard port 443, and an allowlisted host.

    Blocks non-HTTPS schemes, embedded userinfo credentials, unexpected ports,
    trailing-dot hostnames, IP literals (loopback, link-local, RFC1918 private,
    reserved), and untrusted hosts.
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise BhashiniSecurityError(f"BHASHINI {label} URL is empty.")

    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise BhashiniSecurityError(f"BHASHINI {label} URL contains invalid control characters.")

    try:
        parsed = urlsplit(cleaned)
    except ValueError as exc:
        raise BhashiniSecurityError(f"BHASHINI {label} URL is malformed.") from exc

    if parsed.scheme.lower() != "https":
        raise BhashiniSecurityError(
            f"BHASHINI {label} URL must use HTTPS (got '{parsed.scheme or 'none'}')."
        )

    if parsed.username or parsed.password:
        raise BhashiniSecurityError(f"BHASHINI {label} URL must not embed credentials.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise BhashiniSecurityError(f"BHASHINI {label} URL has an invalid port.") from exc

    if port not in (None, 443):
        raise BhashiniSecurityError(
            f"BHASHINI {label} URL cannot target non-standard port {port}."
        )

    host = (parsed.hostname or "").strip().lower()
    if not host or host.endswith(".") or ".." in host:
        raise BhashiniSecurityError(f"BHASHINI {label} URL hostname is missing or malformed.")

    # Reject raw IP literals unconditionally to prevent metadata/private-network SSRF
    try:
        ipaddress.ip_address(host)
        raise BhashiniSecurityError(
            f"BHASHINI {label} URL cannot target a raw IP address ('{host}')."
        )
    except ValueError:
        pass

    normalized_allowlist = _validate_allowlist_entries(allowed_hosts)
    if host not in normalized_allowlist:
        raise BhashiniSecurityError(
            f"BHASHINI {label} host '{host}' is not in the trusted BHASHINI host allowlist."
        )

    return cleaned


def validate_auth_header_name(header_name: str) -> str:
    """Validate inference authorization header name returned from discovery."""
    cleaned = (header_name or "").strip()
    if not cleaned or not _HEADER_NAME_RE.match(cleaned):
        raise BhashiniSecurityError("Discovered inference auth header name is invalid.")
    if cleaned.lower() not in ALLOWED_AUTH_HEADER_NAMES:
        raise BhashiniSecurityError(
            f"Discovered inference auth header '{cleaned}' is not in the allowed header set."
        )
    return cleaned


def validate_auth_header_value(header_value: str) -> str:
    """Validate credential value against empty strings or HTTP header-injection control chars."""
    raw = header_value or ""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise BhashiniSecurityError("BHASHINI credential contains invalid control characters.")
    cleaned = raw.strip()
    if not cleaned:
        raise BhashiniSecurityError("BHASHINI credential value cannot be empty.")
    return cleaned


def redact_secrets(text: str, secrets: Iterable[str]) -> str:
    """Mask any configured or discovered secret tokens from error details and logs."""
    result = text or ""
    for secret in secrets:
        token = (secret or "").strip()
        if len(token) >= 4 and token in result:
            result = result.replace(token, "[REDACTED]")
    return result


def sanitize_error_detail(
    text: str,
    secrets: Iterable[str],
    fallback: str,
    max_len: int = 200,
) -> str:
    """Redact secrets, drop HTML error pages, strip control chars, and cap length."""
    raw = (text or "").strip()
    if not raw or _HTML_SNIPPET_RE.search(raw):
        return fallback
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", raw).strip()
    cleaned = redact_secrets(cleaned, secrets)
    if not cleaned:
        return fallback
    return cleaned[:max_len]


def compute_backoff_delay(
    attempt: int,
    base_seconds: float = 0.5,
    retry_after_header: Optional[str] = None,
    max_delay: float = 5.0,
) -> float:
    """Compute bounded exponential backoff with jitter, honoring small Retry-After hints."""
    if retry_after_header:
        try:
            hinted = float(retry_after_header.strip())
            if hinted > 0:
                return min(hinted, max_delay)
        except ValueError:
            pass
    exp = min(max_delay, base_seconds * (2 ** max(0, attempt)))
    return min(max_delay, exp + random.uniform(0.0, 0.25))
