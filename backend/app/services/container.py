"""The composition root: every long-lived object the app uses, built once and wired together here.

The app's lifespan calls build_services() at startup and puts the result on app.state; routes reach
it through app.api.deps.get_services. Nothing else in app/ constructs these, so each exists once per
process: one Gemini client (~3 s to build on the dev host), one embedding service, one chunk search.
Since Day 15 the search indexes live in Postgres (document_chunks), not in this process.
"""
from dataclasses import dataclass

import boto3
import redis
from botocore.config import Config as BotoConfig
from google import genai

from app.core.config import settings
from app.core.gemini import build_gemini_client
from app.core.prompts import LocalPrompts, PromptRegistry, Prompts
from app.core.tracing import Tracer, build_tracer
from app.db.session import ReadOnlyAutocommitSession
from app.generation.concept_extractor import ConceptExtractor
from app.generation.llm_client import LLMClient
from app.generation.passage_reranker import GeminiPassageReranker
from app.generation.prompt_specs import PASSAGE_RERANKER, PROMPT_SPECS
from app.generation.topic_classifier import TopicClassifier
from app.ingestion.upload_storage import FileStorage, LocalFileStorage, S3FileStorage
from app.retrieval.concept_map_retriever import ConceptMapRetriever
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.embeddings import EMBED_TEXTS_PER_MINUTE, QUERY_MAX_ATTEMPTS, EmbeddingService
from app.retrieval.pg_chunk_search import PgChunkSearch
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.retrieval_service import RetrievalService
from app.services.caches.query_cache import QueryCache
from app.services.caches.semantic_cache import SemanticCache
from app.services.caches.web_cache import WebCache
from app.services.chat_pipeline import ChatPipeline
from app.services.concept_map_service import ConceptMapService
from app.services.indexing_service import IndexingService


def build_file_storage() -> FileStorage:
    """The upload store settings ask for. Building the boto3 client opens no connection."""
    if settings.STORAGE_BACKEND == "local":
        return LocalFileStorage()
    client = boto3.client(
        "s3",
        endpoint_url=settings.SUPABASE_S3_ENDPOINT,
        region_name=settings.SUPABASE_S3_REGION,
        aws_access_key_id=settings.SUPABASE_S3_ACCESS_KEY_ID,
        aws_secret_access_key=settings.SUPABASE_S3_SECRET_ACCESS_KEY.get_secret_value(),
        # Supabase's S3 endpoint serves path-style URLs (endpoint/bucket/key), not bucket subdomains.
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    return S3FileStorage(client, settings.STORAGE_BUCKET)


@dataclass
class Services:
    gemini_client: genai.Client
    redis_client: redis.Redis
    semantic_cache_redis_client: redis.Redis
    file_storage: FileStorage
    # Two embedders on the one client: uploads retry, the chat path doesn't (Day 16).
    embedding_service: EmbeddingService
    query_embedding_service: EmbeddingService
    indexing_service: IndexingService
    retrieval_service: RetrievalService
    llm_client: LLMClient
    semantic_cache: SemanticCache
    chat_pipeline: ChatPipeline
    concept_map_service: ConceptMapService
    # Langfuse (O1, Day 23), or a no-op without keys.
    tracer: Tracer
    # Managed prompts (Day 25): Langfuse versions with the repo copies as fallback, or the repo copies
    # alone when tracing is off.
    prompts: Prompts

    def close(self) -> None:
        self.redis_client.close()
        self.semantic_cache_redis_client.close()
        # Before the tracer: a prompt fetch still running uses its Langfuse client.
        self.prompts.close()
        # Spans wait in memory for the background exporter; shutting down flushes them. Render's free
        # instance sleeps when idle, and this runs on its SIGTERM, so the last traces aren't lost.
        self.tracer.shutdown()


def build_prompts(tracer: Tracer) -> Prompts:
    """The registry when Langfuse is on; otherwise the repo copies (no keys: nothing to fetch from).
    Building it fetches nothing: the lifespan calls warm() once the app is built."""
    if not tracer.enabled:
        return LocalPrompts(PROMPT_SPECS)
    # A prompt nothing uses isn't fetched: with the reranker off its Langfuse version may not exist, and
    # each start would warn about it.
    specs = [spec for spec in PROMPT_SPECS if settings.RERANK_ENABLED or spec.name != PASSAGE_RERANKER]
    return PromptRegistry(
        tracer, specs,
        label=settings.LANGFUSE_PROMPT_LABEL, cache_ttl_seconds=settings.LANGFUSE_PROMPT_CACHE_TTL,
    )


def build_services() -> Services:
    gemini_client = build_gemini_client()
    tracer = build_tracer(settings)
    prompts = build_prompts(tracer)
    redis_client = redis.from_url(settings.redis_url)
    semantic_cache_redis_client = redis.from_url(settings.semantic_cache_redis_url)

    # Uploads: 3 attempts, paced under the free tier's per-text limit within each upload (Day 16).
    embedding_service = EmbeddingService(gemini_client, texts_per_minute=EMBED_TEXTS_PER_MINUTE)
    # The chat path gets one attempt (Day 16): see QUERY_MAX_ATTEMPTS.
    query_embedding_service = EmbeddingService(gemini_client, max_attempts=QUERY_MAX_ATTEMPTS)
    generation_model = settings.GEMINI_GENERATION_MODEL
    retrieval_service = RetrievalService(
        embedding_service=query_embedding_service,
        chunk_search=PgChunkSearch(ReadOnlyAutocommitSession, tracer=tracer),
        query_cache=QueryCache(redis_client),
        web_cache=WebCache(redis_client),
        web_search_enabled=settings.WEB_SEARCH_ENABLED,
        tracer=tracer,
        reranker=(
            GeminiPassageReranker(gemini_client, generation_model, prompts=prompts) if settings.RERANK_ENABLED else None
        ),
    )
    llm_client = LLMClient(gemini_client, generation_model, prompts=prompts)
    semantic_cache = SemanticCache(redis_client=semantic_cache_redis_client, tracer=tracer)

    return Services(
        gemini_client=gemini_client,
        redis_client=redis_client,
        semantic_cache_redis_client=semantic_cache_redis_client,
        file_storage=build_file_storage(),
        embedding_service=embedding_service,
        query_embedding_service=query_embedding_service,
        indexing_service=IndexingService(embedding_service, tracer=tracer),
        retrieval_service=retrieval_service,
        llm_client=llm_client,
        semantic_cache=semantic_cache,
        chat_pipeline=ChatPipeline(
            retrieval_service=retrieval_service,
            llm_client=llm_client,
            topic_classifier=TopicClassifier(gemini_client, generation_model, prompts=prompts),
            semantic_cache=semantic_cache,
            query_decomposer=QueryDecomposer(),
            compressor=SimpleContextCompressor(),
            tracer=tracer,
        ),
        concept_map_service=ConceptMapService(
            ConceptMapRetriever(retrieval_service), ConceptExtractor(gemini_client, generation_model, prompts=prompts), tracer=tracer,
        ),
        tracer=tracer,
        prompts=prompts,
    )
