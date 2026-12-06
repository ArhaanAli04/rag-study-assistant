"""Day 21: the browser's CORS check, end to end through create_app().

Production keeps an exact allowlist (the main Vercel URL). Staging adds ALLOWED_ORIGIN_REGEX so every
Vercel preview of this project can call it, and nothing that merely looks similar can.
"""
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app

PRODUCTION_FRONTEND = "https://rag-study-assistant-chi.vercel.app"
STAGING_PREVIEW_PATTERN = r"^https://rag-study-assistant-[a-z0-9-]+-arhaanali04s-projects\.vercel\.app$"
DEVELOP_PREVIEW = "https://rag-study-assistant-git-develop-arhaanali04s-projects.vercel.app"
DEPLOYMENT_PREVIEW = "https://rag-study-assistant-k3x9qz7ab-arhaanali04s-projects.vercel.app"

HOSTILE_ORIGINS = [
    "https://evil.vercel.app",
    "https://rag-study-assistant-git-develop-someone-else.vercel.app",
    f"{DEVELOP_PREVIEW}.evil.com",
    "https://evil-rag-study-assistant-git-develop-arhaanali04s-projects.vercel.app",
    DEVELOP_PREVIEW.replace("https://", "http://"),
    f"{DEVELOP_PREVIEW}:8443",
]


def preflight(client: TestClient, origin: str) -> tuple[int, str | None]:
    # Without `with`, TestClient skips the lifespan: no database, Redis or Gemini needed for CORS.
    response = client.options(
        "/health",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )
    return response.status_code, response.headers.get("access-control-allow-origin")


def client_for(monkeypatch: pytest.MonkeyPatch, *, origins: str, pattern: str) -> TestClient:
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", origins)
    monkeypatch.setattr(settings, "ALLOWED_ORIGIN_REGEX", pattern)
    return TestClient(create_app())


def test_production_allows_only_its_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    client = client_for(monkeypatch, origins=PRODUCTION_FRONTEND, pattern="")

    assert preflight(client, PRODUCTION_FRONTEND) == (200, PRODUCTION_FRONTEND)
    # A preview must never reach production's API (owner's rule O2).
    assert preflight(client, DEVELOP_PREVIEW) == (400, None)


@pytest.mark.parametrize("origin", [DEVELOP_PREVIEW, DEPLOYMENT_PREVIEW, PRODUCTION_FRONTEND])
def test_staging_allows_this_projects_previews(monkeypatch: pytest.MonkeyPatch, origin: str) -> None:
    client = client_for(monkeypatch, origins=PRODUCTION_FRONTEND, pattern=STAGING_PREVIEW_PATTERN)

    assert preflight(client, origin) == (200, origin)


@pytest.mark.parametrize("origin", HOSTILE_ORIGINS)
def test_staging_refuses_look_alike_origins(monkeypatch: pytest.MonkeyPatch, origin: str) -> None:
    client = client_for(monkeypatch, origins=PRODUCTION_FRONTEND, pattern=STAGING_PREVIEW_PATTERN)

    assert preflight(client, origin) == (400, None)
