"""python -m eval.gate            compare Recall@5 and MRR@5 with the baseline: exit 1 if either fell past its tolerance
python -m eval.gate baseline   rewrite baseline.json from this code (commit it with the reason); refused unless the
                               gate still fails three known breaks (top_k 2, rerank 2, reversed vector scores)
python -m eval.gate record     re-record vectors.npz; needs the eval project's GEMINI_API_KEY

Run from backend/ with EVAL_DATABASE_URL set. Only `record` uses the network. CI runs the first form in the
required `backend` job. On GitHub the table also goes to the run's summary page.
"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import List

from app.core.gemini import build_gemini_client
from eval.gate.runner import (
    BASELINE_PATH, GateError, RecordingEmbeddings, ReplayEmbeddings, baseline_of, evaluate, known_breaks,
    load_vectors, render, save_vectors, verdict,
)
from eval.retrieval.embedding_cache import CachedEmbeddingService
from eval.retrieval.key_guard import assert_eval_key
from eval.retrieval.rate_limit import EMBEDDING_RPM, EMBEDDING_TPM, RateLimiter

logger = logging.getLogger("eval.gate")


def record() -> None:
    assert_eval_key()
    cached = CachedEmbeddingService(build_gemini_client(), limiter=RateLimiter(EMBEDDING_RPM, EMBEDDING_TPM))
    try:
        recorder = RecordingEmbeddings(cached)
        evaluate(recorder)
    finally:
        cached.close()
    save_vectors(recorder.vectors)
    logger.info("recorded %d vectors (%d API calls)", len(recorder.vectors), cached.api_calls)


def write_baseline() -> None:
    embeddings = ReplayEmbeddings(load_vectors())
    result = evaluate(embeddings)
    new = baseline_of(result)
    logger.info("this code: Recall@5 %.3f, MRR@5 %.3f", result.recall_at_5, result.mrr_at_5)
    for q in result.questions:
        if q.missing:
            logger.info("  %s misses %s", q.id, ", ".join(q.missing))
    uncaught: List[str] = []
    for name, broken in known_breaks(embeddings).items():
        outcome = verdict(broken, new)
        logger.info("break %-28s Recall@5 %.3f, MRR@5 %.3f -> %s", name, broken.recall_at_5, broken.mrr_at_5, outcome)
        if outcome != "fail":
            uncaught.append(name)
    if uncaught:
        raise GateError(f"baseline.json not written: the gate would let through {', '.join(uncaught)}. Add harder questions.")
    BASELINE_PATH.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
    logger.info("wrote baseline.json")


def check() -> int:
    if not BASELINE_PATH.exists():
        raise GateError("baseline.json is missing: python -m eval.gate baseline")
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    result = evaluate(ReplayEmbeddings(load_vectors()))
    outcome = verdict(result, baseline)
    report = render(result, baseline, outcome)
    logger.info("%s", report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(report + "\n")
    if outcome == "stale":
        logger.info(
            "::warning title=Retrieval gate::baseline stale, update it: Recall@5 is %.3f, the baseline says %.3f "
            "(python -m eval.gate baseline)", result.recall_at_5, baseline["recall_at_5"],
        )
    if outcome == "fail":
        logger.info(
            "::error title=Retrieval gate::Recall@5 %.3f -> %.3f, MRR@5 %.3f -> %.3f",
            baseline["recall_at_5"], result.recall_at_5, baseline["mrr_at_5"], result.mrr_at_5,
        )
    return 1 if outcome == "fail" else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.gate", description="CI retrieval gate (E3)")
    parser.add_argument("step", nargs="?", default="check", choices=["check", "record", "baseline"])
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    try:
        if args.step == "record":
            record()
        elif args.step == "baseline":
            write_baseline()
        else:
            return check()
    except GateError as error:
        logger.info("::error title=Retrieval gate::%s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
