"""FastAPI serving the built UI (SERVE_FRONTEND=true): API first, SPA fallback, no path escapes."""
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.frontend import mount_frontend


@pytest.fixture()
def site(tmp_path: Path) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<div id=root></div>")
    (dist / "assets" / "index-abc.js").write_text("console.log(1)")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("do not serve")
    app = FastAPI()

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    mount_frontend(app, dist)
    return TestClient(app)


def test_api_routes_win_and_unknown_api_paths_stay_404(site: TestClient) -> None:
    assert site.get("/api/health").json() == {"status": "ok"}
    r = site.get("/api/nope")
    assert r.status_code == 404 and "root" not in r.text


def test_pages_get_the_app_and_files_are_served(site: TestClient) -> None:
    for page in ("/", "/receipts/12", "/admin/activity"):
        r = site.get(page)
        assert r.status_code == 200 and "root" in r.text and r.headers["cache-control"] == "no-cache"
    assert site.get("/assets/index-abc.js").text == "console.log(1)"
    assert site.get("/favicon.svg").text == "<svg/>"


def test_no_files_outside_the_build_folder(site: TestClient) -> None:
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        assert "do not serve" not in site.get(path).text


def test_missing_build_fails_fast(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="npm run build"):
        mount_frontend(FastAPI(), tmp_path / "nothing")


def test_cache_headers_hashed_assets_forever_pages_always_rechecked(site: TestClient) -> None:
    asset = site.get("/assets/index-abc.js")
    assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
    for path in ("/", "/admin/activity", "/favicon.svg"):
        assert site.get(path).headers["cache-control"] == "no-cache"


def test_api_docs_addresses_are_404_not_the_web_page(tmp_path: Path) -> None:
    """With the docs off (production), the page fallback must not answer for them (a 200 looks like open docs)."""
    from app.main import api_docs
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<div id=root></div>")
    app = FastAPI(**api_docs("production"))
    mount_frontend(app, dist)
    site = TestClient(app)
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert site.get(path).status_code == 404
    assert site.get("/documents").status_code == 200  # a real page whose name merely starts the same
