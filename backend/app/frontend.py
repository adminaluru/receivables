"""Serve the built React app from FastAPI (pilot / production), so the UI and the API share one
origin and one port: no CORS, one process, nothing but uvicorn behind the tunnel.

Development is unchanged: `npm run dev` (Vite, port 5173) proxies /api to this server, and
SERVE_FRONTEND stays false.
"""
import os
from os import PathLike
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

# Hashed bundles (assets/index-abc123.js) never change under the same name; index.html must
# always be re-checked so a new build is picked up straight away.
_IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}
_NO_CACHE = {"Cache-Control": "no-cache"}
_API_DOCS = {"docs", "redoc", "openapi.json", "docs/oauth2-redirect"}


class _HashedAssets(StaticFiles):
    """Vite's assets/ folder: every file name carries a content hash, so it can be cached for good."""

    def file_response(self, full_path: PathLike, stat_result: os.stat_result, scope: Scope,
                      status_code: int = 200) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers.update(_IMMUTABLE)
        return response


def mount_frontend(app: FastAPI, dist: Path) -> None:
    """Register the UI routes. Call AFTER all API routers so /api/* always reaches the API."""
    dist = dist.resolve()
    index = dist / "index.html"
    if not index.is_file():
        raise RuntimeError(f"SERVE_FRONTEND=true but {index} is missing. Run `npm run build` in the frontend folder.")

    if (dist / "assets").is_dir():
        app.mount("/assets", _HashedAssets(directory=dist / "assets"), name="assets")

    platform_page = dist / "platform.html"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str, request: Request) -> FileResponse:
        # Unknown API paths stay real 404s instead of returning the web page; so do the API docs'
        # addresses when the docs are off (main.api_docs), so nobody mistakes a 200 for open docs.
        if path == "api" or path.startswith("api/") or path in _API_DOCS:
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (dist / path).resolve()
        # Top-level files from public/ (favicon.svg, ...); never anything outside dist.
        if path and candidate.is_relative_to(dist) and candidate.is_file():
            return FileResponse(candidate, headers=_IMMUTABLE if path.startswith("assets/") else _NO_CACHE)
        # On the platform address every page is the platform page (P7-06a), never the company app;
        # with the platform sign-in off (the demo) there is nothing there.
        from app.platform import hosts
        if hosts.on_platform_host(request):
            from app.config import get_settings
            if get_settings().platform_signin_problem is not None or not platform_page.is_file():
                raise HTTPException(status_code=404, detail="Not Found")
            return FileResponse(platform_page, headers=_NO_CACHE)
        # Every other path is a page of the single-page app (/receipts/12, /admin/activity, ...).
        return FileResponse(index, headers=_NO_CACHE)
