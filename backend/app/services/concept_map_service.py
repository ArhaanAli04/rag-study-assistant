"""
Concept Map Service - Business logic for concept map operations
Handles database operations, retrieval, and extraction
"""

import ast
import json
import logging
from typing import List, Dict, Optional, Any
from datetime import datetime,timezone
from sqlalchemy.orm import Session
from sqlalchemy import desc
from app.core.tracing import NOOP_TRACER, Span, Tracer, UsageSink, usage_span_fields
from app.db.models import Project
from app.db.models.concept_map import ConceptMap, ConceptMapNode
from app.db.scope import DocumentScope
from app.retrieval.concept_map_retriever import ConceptMapRetriever
from app.generation.concept_extractor import ConceptExtractor

logger = logging.getLogger(__name__)


class NoConceptContext(Exception):
    """Retrieval found nothing in the selected sources; no map is built or saved."""


class ConceptExtractionFailed(Exception):
    """Context was found but no concepts came out of it; nothing is saved."""


def no_context_message(use_documents: bool, use_web: bool) -> str:
    if use_documents and use_web:
        return "Neither your documents nor web search found anything on this topic. Try another topic."
    if use_documents:
        return "No passages in your documents match this topic. Try another topic or turn on web search."
    return "Web search found nothing usable on this topic. Try another topic or use your documents."


def off_topic_message(topic: str, use_documents: bool, use_web: bool) -> str:
    """The model found passages but judged none of them to be about the topic."""
    if use_documents and use_web:
        return f"Neither your documents nor the web results seem to cover '{topic}'. Try another topic."
    if use_documents:
        return f"Your documents don't seem to cover '{topic}'. Try another topic or turn on web search."
    return f"The web results don't seem to cover '{topic}'. Try another topic."


def encode_sources(sources: List[str]) -> str:
    # A JSON array: the comma-joined form split "notes, week 3.pdf" into two sources.
    return json.dumps(sources)


def decode_sources(stored: Optional[str]) -> List[str]:
    if not stored:
        return []
    if stored.startswith("["):
        try:
            decoded = json.loads(stored)
        except json.JSONDecodeError:
            decoded = None
        if isinstance(decoded, list):
            return [str(s) for s in decoded]
    return stored.split(",")  # maps saved before Day 17


class ConceptMapService:
    """
    Service layer for concept map operations
    Orchestrates retrieval, extraction, and database operations
    """

    def __init__(
        self, retriever: ConceptMapRetriever, extractor: ConceptExtractor, tracer: Tracer = NOOP_TRACER,
    ) -> None:
        self.retriever = retriever
        self.extractor = extractor
        # Day 23: one trace per generated map; the retrieval spans nest under it on their own.
        self.tracer = tracer

    def generate_concept_map(
        self,
        topic: str,
        user_id: int,
        doc_version: int,
        db: Session,
        use_documents: bool = False,
        use_web: bool = True,
        max_concepts: int = 15,
        max_edges: int = 20,
        project: Optional[Project] = None,
    ) -> Dict[str, Any]:
        """Retrieve → extract → save; returns map_id, nodes, edges, sources, metadata, created_at and
        the project.

        ``project`` (Day 20) is already checked as the user's own and not archived by the route: the
        map searches only its documents and is kept in it. None searches every document of the user
        (Decision 2A) and keeps the map in no project.

        Raises NoConceptContext when the selected sources return nothing or the model flags what they
        returned as off-topic (vector search always returns the nearest chunks, Day 17 live check: a
        "French Revolution" map was built from photosynthesis notes), and ConceptExtractionFailed when
        no concept comes out — in every case nothing is saved, instead of a 0-concept or wrong map.
        """
        with self.tracer.span(
            "concept_map", as_type="chain", input=self.tracer.content(topic),
            metadata={"use_documents": use_documents, "use_web": use_web,
                      "project_id": project.id if project is not None else None},
        ) as root:
            with self.tracer.trace_attributes(user_id=str(user_id), tags=["concept_map"]):
                return self._generate(
                    root, topic, user_id, doc_version, db, use_documents, use_web, max_concepts, max_edges, project,
                )

    def _generate(
        self,
        root: Span,
        topic: str,
        user_id: int,
        doc_version: int,
        db: Session,
        use_documents: bool,
        use_web: bool,
        max_concepts: int,
        max_edges: int,
        project: Optional[Project],
    ) -> Dict[str, Any]:
        logger.info("Generating concept map for user %s", user_id)
        retrieval_result = self.retriever.retrieve_for_concept_map(
            topic=topic,
            user_id=str(user_id),
            doc_version=doc_version,
            scope=DocumentScope.all() if project is None else DocumentScope.project(project.id),
            use_documents=use_documents,
            use_web=use_web,
            max_results=12,
        )
        sources = retrieval_result["sources"]
        root.update(metadata={"documents_found": sources["documents"], "web_found": sources["web"]})
        if sources["total"] == 0:
            # A refusal the user sees as a message (422), not an app failure.
            root.update(level="WARNING", status_message="no passages found")
            raise NoConceptContext(no_context_message(use_documents, use_web))

        extraction_prompt = self.extractor.prompt()
        with self.tracer.span(
            "extract_concepts", as_type="generation", model=self.extractor.model_name,
            metadata={"passages": sources["total"], "max_concepts": max_concepts, **extraction_prompt.span_metadata()},
            prompt=extraction_prompt.link,
        ) as span:
            usage = UsageSink()
            concept_map_data = self.extractor.extract_concepts_from_hybrid_sources(
                topic=topic,
                retrieval_result=retrieval_result,
                max_concepts=max_concepts,
                max_edges=max_edges,
                usage=usage,
                prompt=extraction_prompt,
            )
            span.update(**usage_span_fields(usage))
            # Counts only: the prompt and the model's JSON hold document text (brief, "What goes to Langfuse").
            span.update(output={
                "nodes": len(concept_map_data.get("nodes") or []),
                "edges": len(concept_map_data.get("edges") or []),
                "off_topic": concept_map_data.get("off_topic") is True,
            })
        if concept_map_data.get("off_topic") is True:
            root.update(level="WARNING", status_message="off topic")
            raise NoConceptContext(off_topic_message(topic, use_documents, use_web))
        if not concept_map_data.get("nodes"):
            root.update(level="WARNING", status_message="no concepts extracted")
            raise ConceptExtractionFailed(
                "Couldn't build a concept map from the passages found. Try again or rephrase the topic."
            )

        map_id = self._save_concept_map_to_db(
            user_id=user_id,
            topic=topic,
            concept_map_data=concept_map_data,
            retrieval_result=retrieval_result,
            db=db,
            project_id=project.id if project is not None else None,
        )
        logger.info("Concept map %s saved: %d nodes", map_id, len(concept_map_data["nodes"]))
        return self._format_generate_response(
            map_id=map_id,
            concept_map_data=concept_map_data,
            retrieval_result=retrieval_result,
            project=project,
        )

    def _save_concept_map_to_db(
        self,
        user_id: int,
        topic: str,
        concept_map_data: Dict[str, Any],
        retrieval_result: Dict[str, Any],
        db: Session,
        project_id: Optional[int],
    ) -> int:
        """Save the map and its nodes in one commit; returns the new map's id. A failed commit
        propagates (get_db's close rolls the transaction back)."""
        metadata = concept_map_data.get('metadata', {})
        source_summary = concept_map_data.get('source_summary', {})
        concept_map = ConceptMap(
            user_id=user_id,
            project_id=project_id,
            topic=topic,
            node_count=metadata.get('node_count', 0),
            edge_count=metadata.get('edge_count', 0),
            source_document_count=len(source_summary.get('document_sources', [])),
            source_web_count=len(source_summary.get('web_sources', [])),
            confidence_score=source_summary.get('confidence', 0.0),
            created_at=datetime.utcnow()
        )
        db.add(concept_map)
        db.flush()  # assigns the id the nodes point to

        nodes = concept_map_data.get('nodes', [])
        edges = concept_map_data.get('edges', [])
        for node in nodes:
            db.add(ConceptMapNode(
                map_id=concept_map.id,
                node_id=node.get('id', ''),
                label=node.get('label', ''),
                definition=node.get('definition', ''),
                source_type=node.get('source_type', 'unknown'),
                sources_json=encode_sources(node.get('sources', [])),
            ))
        # Edges have no table; get_concept_map_by_id reads this Python-literal form back.
        concept_map.edges_json = str(edges)
        db.commit()
        logger.info("Saved concept map %s: %d nodes, %d edges", concept_map.id, len(nodes), len(edges))
        return concept_map.id

    def _format_generate_response(
        self,
        map_id: int,
        concept_map_data: Dict[str, Any],
        retrieval_result: Dict[str, Any],
        project: Optional[Project],
    ) -> Dict[str, Any]:
        """
        Format the generate endpoint response
        
        Args:
            map_id: Created concept map ID
            concept_map_data: Concept map data
            retrieval_result: Retrieval result
            
        Returns:
            Formatted response dictionary
        """
        return {
            "map_id": map_id,
            "topic": concept_map_data.get('topic', ''),
            "nodes": concept_map_data.get('nodes', []),
            "edges": concept_map_data.get('edges', []),
            "sources": {
                "total": retrieval_result['sources']['total'],
                "documents": retrieval_result['sources']['documents'],
                "web": retrieval_result['sources']['web'],
                "document_sources": retrieval_result['sources'].get('document_sources', []),
                "web_sources": retrieval_result['sources'].get('web_sources', [])
            },
            "metadata": concept_map_data.get('metadata', {}),
            "created_at": datetime.utcnow().isoformat(),
            "project_id": project.id if project is not None else None,
            "project_name": project.name if project is not None else None,
        }

    def list_user_concept_maps(
        self,
        user_id: int,
        db: Session,
        limit: int = 50,
        offset: int = 0,
        project_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """The user's map summaries, newest first, each with its project (None: no project).
        ``project_id`` (checked as the user's own by the route) keeps only that project's maps."""
        query = (
            db.query(ConceptMap, Project.name)
            .outerjoin(Project, Project.id == ConceptMap.project_id)
            .filter(ConceptMap.user_id == user_id)
        )
        if project_id is not None:
            query = query.filter(ConceptMap.project_id == project_id)
        rows = query.order_by(desc(ConceptMap.created_at)).limit(limit).offset(offset).all()
        return [
            {
                "id": map_obj.id,
                "topic": map_obj.topic,
                "created_at": map_obj.created_at.replace(tzinfo=timezone.utc).isoformat(),
                "node_count": map_obj.node_count,
                "edge_count": map_obj.edge_count,
                "sources": {
                    "documents": map_obj.source_document_count,
                    "web": map_obj.source_web_count
                },
                "confidence": map_obj.confidence_score,
                "project_id": map_obj.project_id,
                "project_name": project_name,
            }
            for map_obj, project_name in rows
        ]

    def get_concept_map_by_id(
        self,
        map_id: int,
        user_id: int,
        db: Session
    ) -> Optional[Dict[str, Any]]:
        """The whole map (nodes, edges, sources, project), or None when it isn't the user's."""
        row = (
            db.query(ConceptMap, Project.name)
            .outerjoin(Project, Project.id == ConceptMap.project_id)
            .filter(ConceptMap.id == map_id, ConceptMap.user_id == user_id)
            .first()
        )
        if row is None:
            logger.warning("Concept map %s not found for user %s", map_id, user_id)
            return None
        concept_map, project_name = row

        nodes = db.query(ConceptMapNode).filter(ConceptMapNode.map_id == map_id).all()
        formatted_nodes = [
            {
                "id": node.node_id,
                "label": node.label,
                "definition": node.definition,
                "source_type": node.source_type,
                "sources": decode_sources(node.sources_json),
            }
            for node in nodes
        ]

        edges = []
        if concept_map.edges_json:
            try:
                edges = ast.literal_eval(concept_map.edges_json)
            except (ValueError, SyntaxError):
                logger.warning("Concept map %s has unreadable edges", map_id)

        return {
            "id": concept_map.id,
            "topic": concept_map.topic,
            "nodes": formatted_nodes,
            "edges": edges,
            "metadata": {
                "node_count": concept_map.node_count,
                "edge_count": concept_map.edge_count,
                "confidence": concept_map.confidence_score
            },
            "sources": {
                "documents": concept_map.source_document_count,
                "web": concept_map.source_web_count
            },
            "created_at": concept_map.created_at.isoformat(),
            "project_id": concept_map.project_id,
            "project_name": project_name,
        }
    
    
    def delete_concept_map(
        self,
        map_id: int,
        user_id: int,
        db: Session
    ) -> bool:
        """
        Delete a concept map
        
        Args:
            map_id: Concept map ID
            user_id: User ID (for ownership verification)
            db: Database session
            
        Returns:
            True if deleted, False if not found
        """
        try:
            # Query concept map with ownership check
            concept_map = db.query(ConceptMap)\
                .filter(ConceptMap.id == map_id)\
                .filter(ConceptMap.user_id == user_id)\
                .first()
            
            if not concept_map:
                logger.warning(f" Concept map {map_id} not found or access denied for user {user_id}")
                return False
            
            # Delete associated nodes
            db.query(ConceptMapNode)\
                .filter(ConceptMapNode.map_id == map_id)\
                .delete()
            
            # Delete concept map
            db.delete(concept_map)
            db.commit()
            
            logger.info(f" Deleted concept map {map_id}")
            return True
            
        except Exception as e:
            db.rollback()
            logger.error(f" Failed to delete concept map: {e}")
            raise
    
    
    def get_source_statistics(
        self,
        user_id: int,
        db: Session
    ) -> Dict[str, Any]:
        """
        Get statistics about concept map sources
        
        Args:
            user_id: User ID
            db: Database session
            
        Returns:
            Source statistics
        """
        try:
            maps = db.query(ConceptMap)\
                .filter(ConceptMap.user_id == user_id)\
                .all()
            
            total_maps = len(maps)
            total_documents = sum(m.source_document_count for m in maps)
            total_web = sum(m.source_web_count for m in maps)
            total_nodes = sum(m.node_count for m in maps)
            total_edges = sum(m.edge_count for m in maps)
            avg_confidence = sum(m.confidence_score for m in maps) / total_maps if total_maps > 0 else 0.0
            
            return {
                "total_maps": total_maps,
                "total_sources": {
                    "documents": total_documents,
                    "web": total_web,
                    "total": total_documents + total_web
                },
                "total_nodes": total_nodes,
                "total_edges": total_edges,
                "average_confidence": round(avg_confidence, 2),
                "maps_per_source_type": {
                    "documents_only": len([m for m in maps if m.source_document_count > 0 and m.source_web_count == 0]),
                    "web_only": len([m for m in maps if m.source_web_count > 0 and m.source_document_count == 0]),
                    "hybrid": len([m for m in maps if m.source_document_count > 0 and m.source_web_count > 0])
                }
            }
            
        except Exception as e:
            logger.error(f" Failed to get statistics: {e}")
            raise
