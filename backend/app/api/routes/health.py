from typing import Dict

from fastapi import APIRouter, Request

from app.core.config import settings

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check(request: Request) -> Dict[str, str]:
    # Shallow on purpose: Render restarts an instance whose /health fails, so it must not depend on
    # Gemini, Redis or the database. `commit` lets post-deploy.yml wait for the new release (Day 22).
    # `tracing` is the tracer the process actually runs (Day 24): with keys that failed to build a client
    # it says "off", so the staging smoke catches an untraced deploy and release.yml an unplanned traced one.
    services = getattr(request.app.state, "services", None)
    tracing_on = services is not None and services.tracer.enabled
    return {
        "status": "ok",
        "commit": settings.RENDER_GIT_COMMIT or "unknown",
        "tracing": "on" if tracing_on else "off",
    }
