"""RC-149 (REQ-SAFE-072, HAZ-010; PRB-035 F11): security headers on every response, whatever the TLS settings.

PRB-035 F11a: the only middleware that set security headers (TLSEnforcementMiddleware) is added only when
TLS_ENABLED is true, which it is not on Cloud Run (TLS ends at Google's front end), so no response carried them.
This pure ASGI middleware is always installed and sets, when the route did not set them itself:

- X-Content-Type-Options: nosniff
- X-Frame-Options: DENY (no API response is ever framed; the document viewer frames signed storage URLs, not the API)
- Referrer-Policy: no-referrer
- Strict-Transport-Security: max-age=31536000; includeSubDomains (Cloud Run answers over HTTPS only)
- Cache-Control: no-store, when the route set none (API answers hold patient data; a route may set its own)

PRB-035 F11b: image and mask bytes of a patient use PATIENT_DATA_CACHE_CONTROL ("private, no-store"): never kept by a
shared cache, nor on disk by the browser.
"""
from __future__ import annotations

PATIENT_DATA_CACHE_CONTROL = "private, no-store"

BASELINE_SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
)
_DEFAULT_CACHE_CONTROL = (b"cache-control", b"no-store")


class BaselineSecurityHeadersMiddleware:
    """Adds the baseline headers to every HTTP response (never replaces one the route set)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {k.lower() for k, _ in headers}
                for name, value in BASELINE_SECURITY_HEADERS + (_DEFAULT_CACHE_CONTROL,):
                    if name not in present:
                        headers.append((name, value))
                message = dict(message)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
