"""Security headers on every response: the API and, with SERVE_FRONTEND=true, the built UI.

The CSP allows only this origin, plus what the UI really loads:
  * style-src 'unsafe-inline': MUI (Emotion) inserts <style> tags at runtime;
  * Google Fonts: Inter, used only by Kalven's public site pages (frontend/index.html);
  * img-src blob: data:: receipt, evidence and logo previews are blob: URLs, and so is the
    camera photo preview planned for Step 6.
Development through Vite (port 5173) never sees these on the page itself, only on /api calls: check the
CSP on the built UI (SERVE_FRONTEND=true).
"""
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from app.config import get_settings

CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    # data:: Vite embeds the small self-hosted font files (Manrope, JetBrains Mono) in the CSS.
    "font-src 'self' data: https://fonts.gstatic.com",
    "img-src 'self' data: blob:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # Client approval links carry their token in the path: never pass it on to another site.
    "Referrer-Policy": "no-referrer",
    # camera=(self): the receipt photo button (Step 6) on this origin only.
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=(), payment=(), usb=()",
}
# max-age only: no includeSubDomains or preload until the domain is decided.
HSTS = "max-age=31536000"


def add_security_headers(app: FastAPI) -> None:
    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        for name, value in HEADERS.items():
            response.headers.setdefault(name, value)
        if get_settings().app_env != "development":
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        return response
