"""Serve the built React app from FastAPI (pilot / production), so the UI and the API share one
origin and one port: no CORS, one process, nothing but uvicorn behind the tunnel.

Development is unchanged: `npm run dev` (Vite, port 5173) proxies /api to this server, and
SERVE_FRONTEND stays false.
"""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

# Hashed bundles (assets/index-abc123.js) never change under the same name; index.html must
# always be re-checked so a new build is picked up straight away.
_IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}
_NO_CACHE = {"Cache-Control": "no-cache"}


def mount_frontend(app: FastAPI, dist: Path) -> None:
    """Register the UI routes. Call AFTER all API routers so /api/* always reaches the API."""
    dist = dist.resolve()
    index = dist / "index.html"
    if not index.is_file():
        raise RuntimeError(f"SERVE_FRONTEND=true but {index} is missing. Run `npm run build` in the frontend folder.")

    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        # Unknown API paths stay real 404s instead of returning the web page.
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (dist / path).resolve()
        # Top-level files from public/ (favicon.svg, ...); never anything outside dist.
        if path and candidate.is_relative_to(dist) and candidate.is_file():
            return FileResponse(candidate, headers=_IMMUTABLE if path.startswith("assets/") else _NO_CACHE)
        # Every other path is a page of the single-page app (/receipts/12, /admin/activity, ...).
        return FileResponse(index, headers=_NO_CACHE)
