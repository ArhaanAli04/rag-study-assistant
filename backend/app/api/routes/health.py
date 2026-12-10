from typing import Dict

from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check() -> Dict[str, str]:
    # Shallow on purpose: Render restarts an instance whose /health fails, so it must not depend on
    # Gemini, Redis or the database. `commit` lets post-deploy.yml wait for the new release (Day 22).
    return {"status": "ok", "commit": settings.RENDER_GIT_COMMIT or "unknown"}
