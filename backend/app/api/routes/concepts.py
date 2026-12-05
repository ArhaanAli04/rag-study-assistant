import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, get_services
from app.api.routes.projects import PROJECT_NOT_FOUND, require_project_target
from app.db.models import User
from app.schemas.concept_maps import (
    ConceptMapDetail,
    DeleteConceptMapResponse,
    GenerateConceptMapRequest,
    GenerateConceptMapResponse,
    ListConceptMapsResponse,
    SourceStatistics,
)
from app.services import project_service
from app.services.concept_map_service import ConceptExtractionFailed, NoConceptContext
from app.services.container import Services
from app.services.project_service import ProjectNotFound

logger = logging.getLogger("rag_assistant.api.concepts")
router = APIRouter(prefix="/api/concepts", tags=["Concept Maps"])


@router.post("/generate", response_model=GenerateConceptMapResponse)
def generate_concept_map(
    request: GenerateConceptMapRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    services: Services = Depends(get_services),
) -> Dict[str, Any]:
    """
    Generate a new concept map

    - Retrieves context from documents and/or web
    - Extracts concepts using LLM
    - Saves to database
    - Returns structured concept map

    ``project_id`` (Day 20): the map searches only that project's documents and is kept in it;
    another user's project → 404, an archived one → 409 (it takes no new content).
    """
    if not request.use_documents and not request.use_web:
        raise HTTPException(status_code=422, detail="Choose at least one source: your documents or web search.")
    project = require_project_target(db, current_user.id, request.project_id)
    try:
        return services.concept_map_service.generate_concept_map(
            topic=request.topic,
            user_id=current_user.id,
            # The retrieval cache keys on it: without it a deleted document kept appearing in maps.
            doc_version=current_user.doc_version,
            db=db,
            use_documents=request.use_documents,
            use_web=request.use_web,
            max_concepts=request.max_concepts,
            max_edges=request.max_edges,
            project=project,
        )
    except NoConceptContext as e:
        raise HTTPException(status_code=422, detail=str(e))
    except ConceptExtractionFailed as e:
        raise HTTPException(status_code=502, detail=str(e))
    except SQLAlchemyError:
        logger.exception("Failed to save a concept map")
        raise HTTPException(status_code=500, detail="Failed to generate concept map")


@router.get("/maps", response_model=ListConceptMapsResponse)
def list_concept_maps(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    project_id: Optional[int] = Query(default=None, description="only this project's maps"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    services: Services = Depends(get_services),
) -> Dict[str, Any]:
    """The user's maps, newest first, each with its project. ``project_id`` (Day 20) lists one
    project's maps (archived ones too: listing adds nothing); another user's project → 404."""
    if project_id is not None:
        try:
            project_service.require_owned(db, current_user.id, project_id)
        except ProjectNotFound:
            raise HTTPException(status_code=404, detail=PROJECT_NOT_FOUND)
    try:
        maps = services.concept_map_service.list_user_concept_maps(
            user_id=current_user.id,
            db=db,
            limit=limit,
            offset=offset,
            project_id=project_id,
        )
    except SQLAlchemyError:
        logger.exception("Failed to list concept maps")
        raise HTTPException(status_code=500, detail="Failed to list concept maps")
    return {"maps": maps, "total": len(maps)}


@router.get("/maps/{map_id}", response_model=ConceptMapDetail)
def get_concept_map(
    map_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    services: Services = Depends(get_services),
) -> Dict[str, Any]:
    """
    Get full details of a specific concept map

    - Includes all nodes and edges
    - Includes source information
    - Verifies user ownership
    """
    try:
        concept_map = services.concept_map_service.get_concept_map_by_id(
            map_id=map_id,
            user_id=current_user.id,
            db=db
        )
    except SQLAlchemyError:
        logger.exception("Failed to get concept map %s", map_id)
        raise HTTPException(status_code=500, detail="Failed to retrieve concept map")
    if not concept_map:
        raise HTTPException(status_code=404, detail="Concept map not found")
    return concept_map


@router.delete("/maps/{map_id}", response_model=DeleteConceptMapResponse)
def delete_concept_map(
    map_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    services: Services = Depends(get_services),
) -> Dict[str, Any]:
    """
    Delete a concept map

    - Verifies user ownership
    - Deletes map and associated nodes
    - Returns confirmation
    """
    try:
        deleted = services.concept_map_service.delete_concept_map(
            map_id=map_id,
            user_id=current_user.id,
            db=db
        )

        if not deleted:
            raise HTTPException(status_code=404, detail="Concept map not found")

        return {
            "message": "Concept map deleted successfully",
            "map_id": map_id
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete concept map: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete concept map")


@router.get("/statistics", response_model=SourceStatistics)
def get_concept_map_statistics(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    services: Services = Depends(get_services),
) -> Dict[str, Any]:
    """
    Get statistics about user's concept maps

    - Total maps created
    - Source breakdown (documents vs web)
    - Average confidence scores
    - Node and edge counts
    """
    try:
        return services.concept_map_service.get_source_statistics(
            user_id=current_user.id,
            db=db
        )
    except Exception as e:
        logger.error(f"Failed to get statistics: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve statistics")
