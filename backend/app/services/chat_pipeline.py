"""The chat pipeline behind GET /chat/stream — the only chat endpoint since Day 9 (POST /chat, a
drifted copy of these steps, was deleted).

guards → session + project + history → semantic cache (scoped to the project, Day 18) → topic tag (started
here, runs beside the rest, Day 29) → decompose → hybrid retrieve per sub-query (in the project's scope) → parent expansion → compress →
grounding → prompt (+ the project's fenced instructions) → stream → store.

Day 23 (O1): each turn is one Langfuse trace ("chat"), with a span per step above.

The SSE frames are a contract with frontend/src/components/ChatWindow.js:
    metadata → token… → message_id → [DONE]       (answer, fresh or replayed from the cache)
    metadata(refused) → token → [DONE]            (guard refusal; not stored, so no message_id)
    metadata → token… → error                     (LLM failure mid-stream)
"""
import datetime
import hashlib
import json
import logging
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Tuple

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models import FailedQuery, Project, User
from app.db.repositories import sessions as sessions_repo
from app.db.scope import DocumentScope
from app.core.errors import UserFriendlyError
from app.core.prompts import ResolvedPrompt
from app.core.tracing import USAGE_UNKNOWN, Span, Tracer, UsageSink, child_span, omit_content, usage_span_fields
from app.generation.llm_client import LLMClient
from app.generation.topic_classifier import TOPIC_TIMEOUT_SECONDS, TopicClassifier
from app.retrieval.confidence import LOW_CONFIDENCE_BELOW
from app.retrieval.context_assembly import CHAT_TOP_K
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.retrieval_service import RetrievalService
from app.services.answer_preparation import prepare_answer
from app.services.caches.semantic_cache import SemanticCache
from app.services.chat_guards import (
    INJECTION_REFUSAL,
    UNSAFE_REFUSAL,
    find_injection_phrase,
    find_unsafe_keyword,
    refusal_sse_events,
)
from app.services.feedback_scores import LOW_CONFIDENCE_REASON, score_failed_query
from app.services.session_service import (
    DEFAULT_TOPIC,
    add_message,
    get_or_create_session,
    get_recent_messages,
)

logger = logging.getLogger("rag_assistant.chat")

TOPIC_MIN_CONFIDENCE = 0.3

NO_CACHE = {"Cache-Control": "no-cache"}


@dataclass(frozen=True)
class _Turn:
    """What the rest of a turn needs from its first transaction, as plain values."""

    session_id: int
    needs_topic: bool
    history: List[Dict[str, str]]
    # Day 18: the session's project decides what the turn searches and which instructions it sends.
    scope: DocumentScope
    project_instructions: Optional[str]

    @property
    def answer_scope_key(self) -> str:
        """The semantic cache's scope for this turn's answer: the document scope, plus a hash of the
        instructions (they change the answer, not the retrieval), so editing them stops replays."""
        if not self.project_instructions:
            return self.scope.cache_key
        digest = hashlib.sha256(self.project_instructions.encode("utf-8")).hexdigest()[:16]
        return f"{self.scope.cache_key}:i{digest}"


@dataclass
class ChatStream:
    """What the route wraps in a StreamingResponse.

    Sync iterators only: Starlette iterates them in its threadpool, and every frame may wait on
    Gemini or the database. An async generator would run that blocking work on the event loop.
    """

    events: Iterator[str]
    headers: Dict[str, str]


def _sse(payload: object) -> str:
    return f"data: {json.dumps(payload)}\n\n"


class ChatPipeline:
    def __init__(
        self,
        retrieval_service: RetrievalService,
        llm_client: LLMClient,
        topic_classifier: TopicClassifier,
        semantic_cache: SemanticCache,
        query_decomposer: QueryDecomposer,
        compressor: SimpleContextCompressor,
        tracer: Tracer,
    ) -> None:
        self.retrieval_service = retrieval_service
        self.llm_client = llm_client
        self.topic_classifier = topic_classifier
        self.semantic_cache = semantic_cache
        self.query_decomposer = query_decomposer
        self.compressor = compressor
        # Day 23 (O1): one trace per turn. Required, not defaulted: the pipeline is built only in the
        # container, and a forgotten tracer would silently leave every chat untraced.
        self.tracer = tracer

    def answer(
        self,
        db: Session,
        user: User,
        query: str,
        session_id: int,
        mode: str,
        new_session_project: Optional[Project] = None,
    ) -> ChatStream:
        """Run everything up to generation now, so a retrieval failure is a normal HTTP error;
        generation then happens while the returned events are streamed.

        ``new_session_project`` is used only if this turn creates the session; the caller loaded it
        through the user (ownership) and checked it isn't archived.

        The turn's trace root outlives this call when a stream is returned: the stream ends it
        (``_generate``, ``_replay_cached``). Every other exit ends it here."""
        user_id_int = user.id
        doc_version = getattr(user, "doc_version", 0)
        with self.tracer.open_trace(
            "chat", input=self.tracer.content(query), metadata={"mode": mode, "top_k": CHAT_TOP_K},
        ) as root:
            try:
                with self.tracer.trace_attributes(user_id=str(user_id_int), tags=[mode]):
                    return self._answer(
                        db, root, user_id_int, doc_version, query, session_id, mode, new_session_project,
                    )
            except BaseException as exc:
                root.record_exception(exc)
                root.end()
                raise

    def _answer(
        self,
        db: Session,
        root: Span,
        user_id_int: int,
        doc_version: int,
        query: str,
        session_id: int,
        mode: str,
        new_session_project: Optional[Project],
    ) -> ChatStream:
        refusal = self._guard(query, user_id_int)
        if refusal is not None:
            reason, message = refusal
            # A refused question is never sent, even with content on: it is an injection attempt or
            # an unsafe request, and the trace only needs to show that it was refused and why.
            root.update(input=omit_content(query), level="WARNING", status_message=f"refused: {reason}")
            root.end()
            return ChatStream(refusal_sse_events(message, session_id, mode), NO_CACHE)

        # The session is opened first (Day 18): its project decides the semantic cache's scope. The
        # turn's transaction is committed inside, so no connection is held during the lookup.
        with self.tracer.span("open_turn") as span:
            turn = self._open_turn(db, user_id_int, session_id, query, new_session_project)
            span.update(metadata={
                "history_messages": len(turn.history),
                "scope": turn.scope.cache_key,
                "project_instructions": turn.project_instructions is not None,
            })

        with self.tracer.trace_attributes(
            session_id=str(turn.session_id),
            metadata={"doc_version": doc_version, "mode": mode, "scope": turn.scope.cache_key},
        ):
            # A follow-up's text ("why?") doesn't say what it is about, so only a chat's first question is looked
            # up or stored (Day 27: 7 of 10 follow-ups matched another topic's answer).
            cached = None if turn.history else self.semantic_cache.lookup(
                query, user_id=user_id_int, user_doc_version=doc_version, mode=mode, scope_key=turn.answer_scope_key,
            )
            if cached:
                root.update(metadata={"semantic_cache": "hit"})
                return self._replay_cached(db, root, user_id_int, mode, cached, turn, query)

            topic_tag = self._start_topic_tag(turn, query)

            prepared = prepare_answer(
                self.retrieval_service, self.query_decomposer, self.compressor, self.llm_client,
                query=query, user_id=str(user_id_int), doc_version=doc_version, top_k=CHAT_TOP_K,
                mode=mode, recent_messages=turn.history,
                scope=turn.scope, project_instructions=turn.project_instructions, tracer=self.tracer,
            )
            root.update(metadata={
                "semantic_cache": "skipped" if turn.history else "miss",
                "grounding_level": prepared.grounding_level,
                "confidence": round(prepared.context.confidence, 2),
                "web_fallback": prepared.context.fallback_used,
                "context_chunks": len(prepared.context.chunks),
            })
        events = self._generate(
            db, root, user_id_int, query, turn, doc_version, mode,
            prepared.prompt, prepared.context.chunks, prepared.context.confidence,
            prepared.context.fallback_used, prepared.grounding_level, topic_tag, prepared.chat_prompt,
        )
        return ChatStream(events, {})

    def _guard(self, query: str, user_id: int) -> Optional[Tuple[str, str]]:
        """(reason, refusal text) when the question is refused, else None.

        Refusals go out as a 200 event stream: EventSource can't read the body of a 400 or a
        text/plain reply and would show a connection error instead. Refused turns are not stored: a
        stored one would be replayed to Gemini as history."""
        with self.tracer.span("guardrail", as_type="guardrail") as span:
            refusal: Optional[Tuple[str, str]] = None
            injection_phrase = find_injection_phrase(query)
            if injection_phrase is not None:
                logger.warning(f"Prompt-injection phrase {injection_phrase!r} refused for user {user_id}")
                refusal = ("injection", INJECTION_REFUSAL)
            elif find_unsafe_keyword(query) is not None:
                refusal = ("unsafe", UNSAFE_REFUSAL)
            span.update(output={"refused": refusal is not None, "reason": refusal[0] if refusal else None})
        return refusal

    def _open_turn(
        self,
        db: Session,
        user_id: int,
        session_id: int,
        query: str,
        new_session_project: Optional[Project],
    ) -> "_Turn":
        """The turn's first transaction (CO6): session, its project, history and the user's message,
        one commit.

        Everything later needs only plain values from here: after the commit the ORM objects are
        expired, and touching one would reload it with another round trip.

        The project row costs no extra round trip for a new chat (the route loaded it and passes the
        object: the identity map holds rows only by weak reference, so an id alone would mean a
        second SELECT) and one SELECT per turn of an existing project chat.
        """
        chat_session, created = get_or_create_session(
            db, user_id, session_id, query, new_session_project.id if new_session_project is not None else None
        )
        if created:
            project = new_session_project
        else:
            project = db.get(Project, chat_session.project_id) if chat_session.project_id is not None else None
        turn = _Turn(
            session_id=chat_session.id,
            # Tag while the session still has the default topic (a new session always does).
            needs_topic=chat_session.topic in (None, DEFAULT_TOPIC),
            # Read BEFORE the current message is added, so the question isn't sent twice; a new
            # session has none, so it skips the query.
            history=[] if created else [
                {"role": m.role, "content": m.content} for m in get_recent_messages(db, chat_session.id)
            ],
            # A project deleted in the same instant leaves project_id set to NULL by its FK; a
            # missing row here means the same: no project.
            scope=DocumentScope.for_chat(project.id if project is not None else None),
            project_instructions=project.instructions if project is not None else None,
        )
        add_message(db, turn.session_id, user_id, role="user", content=query)
        db.commit()
        return turn

    def _start_topic_tag(self, turn: "_Turn", query: str, cached: bool = False) -> "Optional[Future[Optional[str]]]":
        """Tag the session's topic in a thread beside the answer, which must never wait for it (Day 29). None when
        the session has its topic."""
        if not turn.needs_topic:
            return None
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="topic-tag")
        try:
            # In a copy of the context, so the span lands in this turn's trace.
            return executor.submit(copy_context().run, self._classify_topic, turn, query, cached)
        finally:
            executor.shutdown(wait=False)  # takes no more work; the thread ends with the call

    @staticmethod
    def _finished_topic(topic_tag: "Optional[Future[Optional[str]]]") -> Optional[str]:
        """The tag of a finished call. A crash in it costs the tag, never the answer."""
        if topic_tag is None:
            return None
        error = topic_tag.exception()
        if error is not None:
            logger.error("Topic tagging failed: %s", type(error).__name__)
            return None
        return topic_tag.result()

    def _store_late_topic(
        self, db: Session, root: Span, turn: "_Turn", user_id: int, topic_tag: "Future[Optional[str]]",
    ) -> None:
        """After [DONE]: a tag that wasn't ready when the answer was stored, in a transaction of its own (3 round
        trips nobody waits for). Without one the session keeps the default topic and its next message tries again.

        Runs even if the browser closes the stream on [DONE]: Starlette doesn't interrupt a step it has started."""
        wait([topic_tag], timeout=TOPIC_TIMEOUT_SECONDS)
        if not topic_tag.done():
            logger.warning("No topic tag for session %s: the call is still running", turn.session_id)
            return
        topic = self._finished_topic(topic_tag)
        if topic is None:
            return
        with child_span(root, "store_topic"):
            try:
                sessions_repo.set_topic(db, turn.session_id, user_id, topic)
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                logger.exception("Could not store the late topic tag of session %s", turn.session_id)

    def _classify_topic(self, turn: "_Turn", query: str, cached: bool) -> Optional[str]:
        """The session's topic tag, or None. Runs in its own thread: no database access here."""
        label = "tagged (cached)" if cached else "tagged"
        topic_prompt = self.topic_classifier.prompt()
        with self.tracer.span(
            "topic_tagging", as_type="generation", model=self.topic_classifier.model_name,
            input=self.tracer.content(query), metadata=topic_prompt.span_metadata(), prompt=topic_prompt.link,
        ) as span:
            usage = UsageSink()
            try:
                topic_result = self.topic_classifier.classify_topic(query, usage=usage, prompt=topic_prompt)
            # A topic tag is cosmetic: whatever goes wrong, the answer must still be sent.
            except Exception as e:
                logger.error(f"Topic classification error{' (cached)' if cached else ''}: {e}")
                span.update(level="WARNING", status_message=type(e).__name__, metadata={"usage": USAGE_UNKNOWN})
                return None
            span.update(**usage_span_fields(usage))
            span.update(output={
                "topic": self.tracer.content(topic_result["topic"]),
                "confidence": topic_result["confidence"],
            })
        if topic_result["confidence"] <= TOPIC_MIN_CONFIDENCE:
            return None
        logger.info(
            f" Session {turn.session_id} {label}: {topic_result['topic']} "
            f"(confidence: {topic_result['confidence']:.2f})"
        )
        return topic_result["topic"]

    def _replay_cached(
        self,
        db: Session,
        root: Span,
        user_id_int: int,
        mode: str,
        cached: Dict[str, Any],
        turn: "_Turn",
        query: str,
    ) -> ChatStream:
        topic_tag = self._start_topic_tag(turn, query, cached=True)

        def cached_stream() -> Iterator[str]:
            try:
                metadata = {
                    "session_id": turn.session_id,
                    "confidence": cached.get("confidence", 100),
                    "fallback_used": False,
                    "grounding_level": cached.get("grounding_level", "strict"),
                    "sources": cached.get("sources", []),
                    "mode": mode,
                }
                yield _sse({"type": "metadata", "data": metadata})

                cached_answer = cached.get("answer", "")
                for char in cached_answer:
                    yield _sse({"type": "token", "data": char})

                topic_in_time = topic_tag is None or topic_tag.done()
                with child_span(root, "store"):
                    assistant_msg_id, _ = self._close_turn(
                        db, turn.session_id, user_id_int,
                        self._finished_topic(topic_tag) if topic_in_time else None, cached_answer,
                        ",".join([str(s.get("file_name", s.get("url", ""))) for s in cached.get("sources", [])]),
                        trace_id=root.trace_id,
                    )
                yield _sse({"type": "message_id", "data": assistant_msg_id})
                yield "data: [DONE]\n\n"
                root.update(output=self.tracer.content(cached_answer))
                if topic_tag is not None and not topic_in_time:
                    self._store_late_topic(db, root, turn, user_id_int, topic_tag)
            except BaseException as exc:
                root.record_exception(exc)
                raise
            finally:
                root.end()

        return ChatStream(cached_stream(), {**NO_CACHE, "Connection": "keep-alive"})

    @staticmethod
    def _close_turn(
        db: Session,
        session_id: int,
        user_id: int,
        topic: Optional[str],
        answer: str,
        sources: str,
        trace_id: Optional[str],
        failed_query: Optional[FailedQuery] = None,
    ) -> Tuple[int, Optional[int]]:
        """The turn's last transaction (CO6): the topic tag, any failed query added during the turn,
        and the assistant's message with its trace id (Day 24), one commit.

        Returns the message id and the failed query's id, both read back by the message's flush (it
        flushes the pending failed query too) and before the commit, which expires the objects:
        reading an id afterwards would cost a SELECT."""
        if topic is not None:
            sessions_repo.set_topic(db, session_id, user_id, topic)
        message_id = add_message(
            db, session_id, user_id, role="assistant", content=answer, sources=sources, trace_id=trace_id,
        )
        failed_query_id = failed_query.id if failed_query is not None else None
        db.commit()
        return message_id, failed_query_id

    def _commit_failed_query(self, db: Session, failed_query: Optional[FailedQuery], trace_id: Optional[str]) -> None:
        """After a stream error: keep the failed query the turn may have logged (no assistant message),
        and mirror it as a score once committed."""
        if not db.new:
            return
        try:
            db.flush()
            failed_query_id = failed_query.id if failed_query is not None else None
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            logger.exception("Could not store the failed query after a stream error")
            return
        score_failed_query(self.tracer, trace_id, failed_query_id, LOW_CONFIDENCE_REASON)

    def _generate(
        self,
        db: Session,
        root: Span,
        user_id_int: int,
        query: str,
        turn: "_Turn",
        doc_version: int,
        mode: str,
        prompt: Dict[str, Any],
        compressed_context: List[Dict[str, Any]],
        final_confidence: float,
        any_fallback: bool,
        grounding_level: str,
        topic_tag: "Optional[Future[Optional[str]]]",
        chat_prompt: ResolvedPrompt,
    ) -> Iterator[str]:
        """The stream. Its spans are explicit children of ``root`` (child_span): each frame runs in a
        fresh copy of the context, so no span is "current" here. ``root`` ends in ``finally``."""
        chat_session_id = turn.session_id
        failed_query: Optional[FailedQuery] = None
        try:
            metadata = {
                "session_id": chat_session_id,
                "confidence": final_confidence,
                "fallback_used": any_fallback,
                "grounding_level": grounding_level,
                "sources": [c["metadata"] for c in compressed_context],
                "mode": mode,
            }
            yield _sse({"type": "metadata", "data": metadata})

            if final_confidence < LOW_CONFIDENCE_BELOW:
                # Only added here (no SQL yet): it is written with the assistant's message, so no
                # transaction stays open while the answer streams.
                failed_query = FailedQuery(
                    user_id=user_id_int,
                    session_id=chat_session_id,
                    query=query,
                    confidence=final_confidence,
                    feedback=None,
                    reason=LOW_CONFIDENCE_REASON,
                    comment=f"Automatic log: confidence={final_confidence}",
                    timestamp=datetime.datetime.utcnow(),
                )
                db.add(failed_query)

            full_answer = ""
            usage = UsageSink()
            with child_span(
                root, "generation", as_type="generation", model=self.llm_client.model_name,
                input=self.tracer.content(prompt),
                # Links the managed prompt version (Day 25), so Langfuse can compare versions by latency,
                # tokens, cost and the trace's scores.
                prompt=chat_prompt.link,
                metadata={
                    **chat_prompt.span_metadata(),
                    "history_messages": len(prompt.get("contents", [])),
                    "prompt_chars": len(prompt.get("system_instruction", "")) + len(prompt.get("current_user_text", "")),
                    # Replaced once the stream ends normally; an error or a disconnect leaves "unknown".
                    "usage": USAGE_UNKNOWN,
                },
            ) as generation:
                first_token = True
                for token in self.llm_client.stream_answer(prompt, usage=usage):
                    if first_token:
                        # Time to first token, shown by Langfuse as the generation's latency split.
                        generation.update(completion_start_time=datetime.datetime.now(datetime.timezone.utc))
                        first_token = False
                    full_answer += token
                    yield _sse({"type": "token", "data": token})
                generation.update(output=self.tracer.content(full_answer), metadata={"answer_chars": len(full_answer)})
                generation.update(**usage_span_fields(usage))

            topic_in_time = topic_tag is None or topic_tag.done()
            with child_span(root, "store"):
                assistant_msg_id, failed_query_id = self._close_turn(
                    db, chat_session_id, user_id_int,
                    self._finished_topic(topic_tag) if topic_in_time else None, full_answer,
                    ",".join([c["metadata"].get("file_name", c["metadata"].get("url", "")) for c in compressed_context]),
                    trace_id=root.trace_id, failed_query=failed_query,
                )
            # Day 24: the low-confidence log, mirrored on this turn's trace (queued, never blocks).
            score_failed_query(self.tracer, root.trace_id, failed_query_id, LOW_CONFIDENCE_REASON)
            yield _sse({"type": "message_id", "data": assistant_msg_id})
            yield "data: [DONE]\n\n"

            if not turn.history:
                resp_dict = {
                    "answer": full_answer,
                    "session_id": chat_session_id,
                    "confidence": final_confidence,
                    "fallback_used": any_fallback,
                    "grounding_level": grounding_level,
                    "sources": [c["metadata"] for c in compressed_context],
                    "followups": [],
                }
                with child_span(root, "semantic_cache.store"):
                    self.semantic_cache.store(
                        query, resp_dict, user_id=user_id_int, user_doc_version=doc_version, mode=mode,
                        scope_key=turn.answer_scope_key,
                    )
            root.update(output=self.tracer.content(full_answer))
            if topic_tag is not None and not topic_in_time:
                self._store_late_topic(db, root, turn, user_id_int, topic_tag)

        except RuntimeError as e:
            error_type = UserFriendlyError.classify_error(e)
            error_response = UserFriendlyError.get_message(error_type)
            logger.error(f"Stream RuntimeError ({error_type}): {e}")
            root.record_exception(e)
            self._commit_failed_query(db, failed_query, root.trace_id)
            yield _sse({"type": "error", "data": error_response["error"]})
        # Last resort once the 200 and headers are sent: the client can only be told in-stream.
        except Exception as e:
            logger.error(f"Unexpected stream error: {e}")
            root.record_exception(e)
            self._commit_failed_query(db, failed_query, root.trace_id)
            error_response = UserFriendlyError.get_message("unknown")
            yield _sse({"type": "error", "data": error_response["error"]})
        except GeneratorExit as exc:
            # The user closed the stream: recorded as "client disconnected", not as an error.
            root.record_exception(exc)
            raise
        finally:
            root.end()
