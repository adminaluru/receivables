"""Two addresses, one server: the company app and the platform pages never answer on each other's.

    /api/platform/*   only on PLATFORM_HOST, and only while the platform sign-in is on
                      (config.platform_signin_problem: never in the demo); otherwise 404
    any other /api/*  never on PLATFORM_HOST (404), except /api/health
    web pages         on PLATFORM_HOST the platform page (platform.html), elsewhere the company app

The address is the request's Host header without its port. In development Vite passes it through
unchanged (vite.config.ts); in production cloudflared does.
"""
from starlette.requests import Request

from app.config import get_settings

PREFIX = "/api/platform"
_ALWAYS_ALLOWED = {"/api/health"}


def hostname(request: Request) -> str:
    host = request.headers.get("host", "").strip().lower()
    if host.startswith("["):  # [::1]:8000
        return host.split("]")[0] + "]"
    return host.split(":")[0]


def on_platform_host(request: Request) -> bool:
    expected = get_settings().platform_hostname
    return bool(expected) and hostname(request) == expected


def is_platform_path(path: str) -> bool:
    return path == PREFIX or path.startswith(PREFIX + "/")


def refused(request: Request) -> bool:
    """True when this request must get a plain 404 because it came to the wrong address."""
    path = request.url.path
    if is_platform_path(path):
        return get_settings().platform_signin_problem is not None or not on_platform_host(request)
    if path == "/api" or path.startswith("/api/"):
        return on_platform_host(request) and path not in _ALWAYS_ALLOWED
    return False
