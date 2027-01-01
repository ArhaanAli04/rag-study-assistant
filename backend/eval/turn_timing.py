"""python -m eval.turn_timing [--web --max-searches 16]   (run from backend/, through scripts/eval.ps1)

How long a first turn waits before its first frame, before and after Day 29 (CO2): topic tagging, then the parts of the
question one after another; against tagging beside parts searched in parallel. Real Gemini, Postgres and (with --web)
Tavily calls, nothing cached, the two orders alternating per question. Excluded: the session's own database
writes and the semantic-cache lookup, which didn't change.
"""
import argparse
import datetime
import logging
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from statistics import fmean, median
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.gemini import build_gemini_client
from app.db.scope import DocumentScope
from app.generation.topic_classifier import TopicClassifier
from app.retrieval import context_assembly
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.embeddings import QUERY_MAX_ATTEMPTS, EmbeddingService
from app.retrieval.pg_chunk_search import PgChunkSearch
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.retrieval_service import RetrievalService
from eval.retrieval.__main__ import DEFAULT_DATASET
from eval.retrieval.corpus import index_corpus
from eval.retrieval.dataset import load_questions
from eval.retrieval.embedding_cache import CachedEmbeddingService
from eval.retrieval.key_guard import assert_eval_key
from eval.retrieval.rate_limit import EMBEDDING_RPM, EMBEDDING_TPM, RateLimiter
from eval.retrieval.runner import RESULTS_DIR, NoQueryCache

QUESTION_IDS = ("h-05", "g-013", "g-021", "g-052")  # each splits into exactly two parts

logger = logging.getLogger("eval.turn_timing")


class NoWebCache:
    def get(self, query: str) -> Optional[List[Dict[str, Any]]]:
        return None

    def set(self, query: str, results: List[Dict[str, Any]]) -> None:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.turn_timing", description="Wait before the first frame (CO2)")
    parser.add_argument("--web", action="store_true", help="live Tavily searches: one per part and order, 2 credits each")
    parser.add_argument("--max-searches", type=int, default=0, help="refuse to start if the run needs more")
    parser.add_argument("--label", default="turn-timing")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    by_id = {q.id: q.question for q in load_questions(DEFAULT_DATASET)}
    questions = {i: by_id[i] for i in QUESTION_IDS}
    decomposer = QueryDecomposer()
    searches = 2 * sum(len(decomposer.decompose(q)) for q in questions.values()) if args.web else 0
    if searches > args.max_searches:
        raise SystemExit(f"this run makes {searches} Tavily searches; allow them with --max-searches {searches}")

    assert_eval_key()
    client = build_gemini_client()
    corpus_embeddings = CachedEmbeddingService(client, limiter=RateLimiter(EMBEDDING_RPM, EMBEDDING_TPM))
    try:
        corpus = index_corpus(corpus_embeddings)
    finally:
        corpus_embeddings.close()
    service = RetrievalService(
        EmbeddingService(client, max_attempts=QUERY_MAX_ATTEMPTS), PgChunkSearch(corpus.session_factory),
        NoQueryCache(), NoWebCache(), web_search_enabled=args.web, l1_cache_enabled=False,
    )
    tagger = TopicClassifier(client, settings.GEMINI_GENERATION_MODEL)

    def assemble(question: str, at_once: int) -> None:
        context_assembly.MAX_PARALLEL_SEARCHES = at_once
        context_assembly.assemble_context(
            service, decomposer, SimpleContextCompressor(), query=question, user_id=corpus.user_id, doc_version=0,
            top_k=context_assembly.CHAT_TOP_K, scope=DocumentScope.all(),
        )

    def before(question: str) -> Dict[str, float]:
        started = time.perf_counter()
        tagger.classify_topic(question)
        tagged = time.perf_counter()
        assemble(question, 1)
        ended = time.perf_counter()
        return {"tag": tagged - started, "retrieval": ended - tagged, "wait": ended - started}

    def after(question: str) -> Dict[str, float]:
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=1) as executor:
            tag: Future[float] = executor.submit(lambda: (tagger.classify_topic(question), time.perf_counter())[1])
            assemble(question, 3)
            ended = time.perf_counter()
            tag_seconds = tag.result() - started
        return {"tag": tag_seconds, "retrieval": ended - started, "wait": ended - started}

    # Open the connections first, so the arm that runs first doesn't pay for them; without a paid search.
    service.web_search_enabled = False
    assemble("warm up", 1)
    tagger.classify_topic("warm up")
    service.web_search_enabled = args.web
    rows: List[Dict[str, Any]] = []
    for number, (question_id, question) in enumerate(questions.items()):
        arms = {"before": before, "after": after}
        order = list(arms) if number % 2 == 0 else list(reversed(arms))
        measured = {name: arms[name](question) for name in order}
        rows.append({"id": question_id, "first": order[0], **measured})
        logger.info("%s done", question_id)

    today = datetime.date.today().isoformat()
    lines = [
        f"# Wait before the first frame, web search {'on' if args.web else 'off'} — {today}", "",
        "Seconds, on the development machine. Before: tag, then parts one by one. After: parts in parallel, tag beside them.", "",
        "| Question | Ran first | Before: tag | Before: retrieval | **Before: wait** | After: tag (not waited for) | **After: wait** |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        b, a = row["before"], row["after"]
        lines.append(f"| {row['id']} | {row['first']} | {b['tag']:.2f} | {b['retrieval']:.2f} | {b['wait']:.2f} | {a['tag']:.2f} | {a['wait']:.2f} |")
    for name, average in (("mean", fmean), ("median", median)):
        cells = [average(r[arm][part] for r in rows) for arm, part in (
            ("before", "tag"), ("before", "retrieval"), ("before", "wait"), ("after", "tag"), ("after", "wait"))]
        lines.append(f"| {name} | | " + " | ".join(f"{c:.2f}" for c in cells) + " |")
    path: Path = RESULTS_DIR / f"{today}-{args.label}-web-{'on' if args.web else 'off'}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    logger.info("wrote %s\n%s", path, "\n".join(lines))


if __name__ == "__main__":
    main()
