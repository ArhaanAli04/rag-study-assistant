"""python -m eval.retrieval --config baseline [--label before-b8] [--limit 10]   (run from backend/)

Needs GEMINI_API_KEY for the first run (embeddings; later runs hit the on-disk cache), and
TAVILY_API_KEY only for --config web. No Redis, no database. GEMINI_API_KEY must be the eval
project's key, set as an environment variable; the run refuses to start on .env's production key.
"""
import argparse
import json
import logging
from pathlib import Path

from app.core.config import settings
from app.core.gemini import build_gemini_client
from eval.generation.answer_cache import ResultCache
from eval.retrieval.configs import CONFIGS
from eval.retrieval.corpus import index_corpus
from eval.retrieval.dataset import load_questions, problems_against_corpus
from eval.retrieval.embedding_cache import CachedEmbeddingService
from eval.retrieval.generate_questions import DailyQuotaExhausted
from eval.retrieval.key_guard import assert_eval_key
from eval.retrieval.rate_limit import EMBEDDING_RPM, EMBEDDING_TPM, GENERATION_RPM, RateLimiter
from eval.retrieval.reranking import CachedReranker
from eval.retrieval.runner import RESULTS_DIR, run, write_results

DEFAULT_DATASET = Path(__file__).resolve().parent.parent / "datasets" / "retrieval_v1.jsonl"

logger = logging.getLogger("eval.retrieval")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.retrieval", description="Retrieval eval (E4)")
    parser.add_argument("--config", required=True, choices=sorted(CONFIGS))
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--label", help="suffix for the result files, e.g. before-b8")
    parser.add_argument("--limit", type=int, help="only the first N questions (smoke runs)")
    parser.add_argument("--ids", help="comma-separated question ids, in this order (before --limit)")
    parser.add_argument("--fresh-rerank", action="store_true", help="ignore stored rerank replies: time every question anew")
    parser.add_argument("--against", type=Path, help="an earlier results JSON to compare with, question by question")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = CONFIGS[args.config]
    questions = load_questions(args.dataset)
    if args.ids:
        by_id = {q.id: q for q in questions}
        wanted = [i.strip() for i in args.ids.split(",") if i.strip()]
        missing = [i for i in wanted if i not in by_id]
        if missing:
            raise SystemExit(f"unknown question ids: {', '.join(missing)}")
        questions = [by_id[i] for i in wanted]
    if args.limit:
        questions = questions[: args.limit]

    against = json.loads(args.against.read_text(encoding="utf-8")) if args.against else None

    assert_eval_key()
    client = build_gemini_client()
    embeddings = CachedEmbeddingService(client, limiter=RateLimiter(EMBEDDING_RPM, EMBEDDING_TPM))
    replies = ResultCache()
    reranker = CachedReranker(
        client, settings.GEMINI_GENERATION_MODEL, replies, RateLimiter(GENERATION_RPM), fresh=args.fresh_rerank
    ) if config.rerank else None
    try:
        corpus = index_corpus(embeddings)
        indexing_calls = embeddings.api_calls
        problems = problems_against_corpus(questions, corpus.page_texts())
        if problems:
            raise SystemExit("dataset does not match the corpus:\n  " + "\n  ".join(problems))
        result = run(config, corpus, questions, args.dataset, reranker, against)
        result.meta["embedding_cache"] = {
            "hits": embeddings.hits,
            "api_calls": embeddings.api_calls,
            "api_calls_indexing": indexing_calls,
        }
    except DailyQuotaExhausted as exc:
        raise SystemExit(f"{exc}; re-run after the reset, the replies so far are cached") from exc
    finally:
        embeddings.close()
        replies.close()

    for path in write_results(result, args.results_dir, args.label):
        logger.info("wrote %s", path)


if __name__ == "__main__":
    main()
