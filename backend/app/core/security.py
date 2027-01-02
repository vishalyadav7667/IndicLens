"""ASGI security middleware for request-size enforcement, rate limiting, and HTTP headers."""

from __future__ import annotations

import ipaddress
import json
import math
import time
from collections import OrderedDict, deque
from typing import Callable, Deque, Dict, Iterable, List, Optional, Tuple

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings, get_settings


class _RequestBodyTooLargeError(Exception):
    """Internal control-flow exception raised when streaming body exceeds limit."""


def _header_value(headers: Iterable[Tuple[bytes, bytes]], name: bytes) -> Optional[str]:
    target = name.lower()
    for key, val in headers:
        if key.lower() == target:
            return val.decode("latin-1").strip()
    return None


async def _send_json_error(
    send: Send,
    status_code: int,
    message: str,
    detail: Optional[str] = None,
    extra_headers: Optional[List[Tuple[bytes, bytes]]] = None,
) -> None:
    payload: Dict[str, object] = {"detail": {"message": message}}
    if detail:
        payload["detail"] = {"message": message, "detail": detail}
    body = json.dumps(payload).encode("utf-8")

    headers: List[Tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if extra_headers:
        headers.extend(extra_headers)

    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": headers,
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": body,
            "more_body": False,
        }
    )


def _is_trusted_proxy(ip_str: str, trusted_entries: Iterable[str]) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return ip_str in trusted_entries

    for entry in trusted_entries:
        try:
            if "/" in entry:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            elif addr == ipaddress.ip_address(entry):
                return True
        except ValueError:
            if ip_str == entry:
                return True
    return False


def resolve_client_ip(
    headers: Iterable[Tuple[bytes, bytes]],
    direct_host: Optional[str],
    settings: Settings,
) -> str:
    """Resolve client IP without trusting arbitrary forwarded headers.

    Only parses X-Forwarded-For when TRUST_PROXY_HEADERS=true AND the direct
    socket peer matches TRUSTED_PROXY_IPS (exact IP or CIDR range).
    """
    peer = (direct_host or "").strip() or "unknown"
    trusted = settings.trusted_proxy_ips
    if not settings.trust_proxy_headers or not _is_trusted_proxy(peer, trusted):
        return peer

    xff = _header_value(headers, b"x-forwarded-for")
    if xff:
        hops = [part.strip() for part in xff.split(",") if part.strip()]
        # Walk right-to-left skipping known trusted proxy hops
        for hop in reversed(hops):
            if not _is_trusted_proxy(hop, trusted):
                return hop
        if hops:
            return hops[0]

    real_ip = _header_value(headers, b"x-real-ip")
    if real_ip:
        return real_ip

    return peer


class RequestSizeLimitMiddleware:
    """Pure ASGI middleware enforcing request body limits before multipart parsing."""

    def __init__(
        self,
        app: ASGIApp,
        settings_provider: Callable[[], Settings] = get_settings,
    ) -> None:
        self.app = app
        self._settings_provider = settings_provider

    def _limit_for_request(self, method: str, path: str, cfg: Settings) -> Optional[int]:
        if method in ("GET", "HEAD", "OPTIONS"):
            return None
        if method == "POST" and path == "/api/ocr/extract":
            return cfg.max_ocr_request_bytes
        return cfg.max_json_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        cfg = self._settings_provider()
        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        max_bytes = self._limit_for_request(method, path, cfg)
        if max_bytes is None:
            await self.app(scope, receive, send)
            return

        headers = scope.get("headers", [])
        raw_content_length = _header_value(headers, b"content-length")
        if raw_content_length is not None:
            try:
                content_length = int(raw_content_length)
            except ValueError:
                await _send_json_error(
                    send,
                    status_code=400,
                    message="Invalid Content-Length header.",
                )
                return
            if content_length < 0:
                await _send_json_error(
                    send,
                    status_code=400,
                    message="Invalid Content-Length header.",
                )
                return
            if content_length > max_bytes:
                limit_mb = cfg.max_upload_size_mb
                msg = (
                    f"Request exceeds the maximum allowed upload envelope (~{limit_mb} MB + multipart overhead)."
                    if path == "/api/ocr/extract"
                    else f"Request body exceeds the maximum allowed limit ({max_bytes} bytes)."
                )
                await _send_json_error(send, status_code=413, message=msg)
                return

        bytes_received = 0
        too_large = False
        response_started = False

        async def bounded_receive() -> Message:
            nonlocal bytes_received, too_large
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                bytes_received += len(chunk)
                if bytes_received > max_bytes:
                    too_large = True
                    raise _RequestBodyTooLargeError()
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if too_large:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, bounded_receive, tracked_send)
        except _RequestBodyTooLargeError:
            too_large = True

        if too_large and not response_started:
            limit_mb = cfg.max_upload_size_mb
            msg = (
                f"Request exceeds the maximum allowed upload envelope (~{limit_mb} MB + multipart overhead)."
                if path == "/api/ocr/extract"
                else f"Request body exceeds the maximum allowed limit ({max_bytes} bytes)."
            )
            await _send_json_error(send, status_code=413, message=msg)


class SlidingWindowRateLimiter:
    """Process-local sliding-window rate limiter with strict bounded LRU memory."""

    def __init__(self, max_buckets: int = 4096) -> None:
        self._buckets: OrderedDict[Tuple[str, str], Deque[float]] = OrderedDict()
        self._max_buckets = max(1, max_buckets)
        self._calls = 0

    def reset(self) -> None:
        """Clear all tracked rate-limit timestamps (useful for tests)."""
        self._buckets.clear()
        self._calls = 0

    def check(
        self,
        client_ip: str,
        bucket: str,
        limit: int,
        window_seconds: int,
        now: Optional[float] = None,
    ) -> Tuple[bool, int, int]:
        """Record a request if under limit.

        Returns (allowed, remaining, retry_after_seconds).
        """
        current = now if now is not None else time.monotonic()
        cutoff = current - window_seconds
        key = (client_ip, bucket)

        self._calls += 1
        if self._calls % 256 == 0 or len(self._buckets) >= self._max_buckets:
            self._evict_stale(cutoff)

        timestamps = self._buckets.get(key)
        if timestamps is None:
            while len(self._buckets) >= self._max_buckets:
                self._buckets.popitem(last=False)
            timestamps = deque()
            self._buckets[key] = timestamps
        else:
            self._buckets.move_to_end(key)

        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

        if len(timestamps) >= limit:
            oldest = timestamps[0]
            retry_after = max(1, math.ceil((oldest + window_seconds) - current))
            return False, 0, retry_after

        timestamps.append(current)
        remaining = max(0, limit - len(timestamps))
        return True, remaining, 0

    def _evict_stale(self, cutoff: float) -> None:
        stale_keys = [
            key
            for key, queue in self._buckets.items()
            if not queue or queue[-1] <= cutoff
        ]
        for key in stale_keys:
            self._buckets.pop(key, None)


class RateLimitMiddleware:
    """Pure ASGI middleware applying configurable process-local rate limits."""

    def __init__(
        self,
        app: ASGIApp,
        limiter: Optional[SlidingWindowRateLimiter] = None,
        settings_provider: Callable[[], Settings] = get_settings,
    ) -> None:
        self.app = app
        self.limiter = limiter or SlidingWindowRateLimiter()
        self._settings_provider = settings_provider

    def _bucket_and_limit(self, method: str, path: str, cfg: Settings) -> Optional[Tuple[str, int]]:
        if method == "OPTIONS" or path == "/api/health" or not path.startswith("/api/"):
            return None
        if method == "POST" and path == "/api/ocr/extract":
            return "ocr", cfg.rate_limit_ocr_requests
        if method == "POST" and path == "/api/translate":
            return "translate", cfg.rate_limit_translate_requests
        return "general", cfg.rate_limit_general_requests

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        cfg = self._settings_provider()
        if not cfg.rate_limit_enabled:
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        target = self._bucket_and_limit(method, path, cfg)
        if target is None:
            await self.app(scope, receive, send)
            return

        bucket, limit = target
        client_tuple = scope.get("client")
        direct_host = client_tuple[0] if isinstance(client_tuple, tuple) and client_tuple else None
        client_ip = resolve_client_ip(scope.get("headers", []), direct_host, cfg)

        allowed, remaining, retry_after = self.limiter.check(
            client_ip=client_ip,
            bucket=bucket,
            limit=limit,
            window_seconds=cfg.rate_limit_window_seconds,
        )

        if not allowed:
            await _send_json_error(
                send,
                status_code=429,
                message="Rate limit exceeded. Please wait before sending more requests.",
                detail=f"Retry after {retry_after} second(s).",
                extra_headers=[
                    (b"retry-after", str(retry_after).encode("ascii")),
                    (b"x-ratelimit-limit", str(limit).encode("ascii")),
                    (b"x-ratelimit-remaining", b"0"),
                ],
            )
            return

        async def send_with_ratelimit_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-ratelimit-limit", str(limit).encode("ascii")))
                headers.append((b"x-ratelimit-remaining", str(remaining).encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_ratelimit_headers)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware setting baseline HTTP security headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {k.lower() for k, _ in headers}

                defaults = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"x-xss-protection", b"0"),
                ]
                if path.startswith("/api/"):
                    defaults.append((b"cache-control", b"no-store"))

                for key, val in defaults:
                    if key not in existing:
                        headers.append((key, val))

                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_security_headers)
