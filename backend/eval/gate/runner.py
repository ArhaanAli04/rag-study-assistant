"""Index the public gate corpus, retrieve for its questions, and compare Recall@5 and MRR@5 with the baseline.

The corpus is written for the gate because the repo, and so CI, is public while the real eval corpus is private.
Its numbers therefore say "retrieval changed", never "how good retrieval is" (that is eval.retrieval and
eval.golden). Everything but the embedding model is the real code: PDF parser, chunker, IndexingService,
Postgres search, fusion, rerank. Vectors are replayed from vectors.npz, so two runs differ only if the code does.
"""
import json
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean
from typing import Any, Dict, List, Literal, Optional, Sequence

import numpy as np
from sqlalchemy.orm import sessionmaker

from app.db.scope import DocumentScope
from app.retrieval.context_assembly import RERANK_TOP_K
from app.retrieval.embeddings import EMBEDDING_DIM, EMBEDDING_MODEL, EmbeddingService
from app.retrieval.pg_chunk_search import Candidates
from app.retrieval.retrieval_service import ChunkSearch
from eval.retrieval import metrics
from eval.retrieval.configs import CONFIGS, METRIC_K, SERVED_TOP_K
from eval.retrieval.corpus import index_corpus, write_manifest
from eval.retrieval.dataset import EvalQuestion, load_questions, problems_against_corpus
from eval.retrieval.embedding_cache import embedding_key
from eval.retrieval.runner import build_retrieval_service, page_key
from scripts.smoke import build_pdf

GATE_DIR = Path(__file__).resolve().parent
CORPUS_PATH = GATE_DIR / "corpus.jsonl"
QUESTIONS_PATH = GATE_DIR / "questions.jsonl"
VECTORS_PATH = GATE_DIR / "vectors.npz"
BASELINE_PATH = GATE_DIR / "baseline.json"
# Its own user, so a local gate run doesn't replace the private corpus indexed in rag_eval.
GATE_USER_EMAIL = "retrieval-gate@eval.invalid"
PDF_LINE_CHARS = 90

# How much a PR may lose without updating the baseline (owner, Day 27). Not a noise allowance: a run is
# deterministic. MRR@5 blocks too because fusing the vector half backwards (B8) left Recall@5 unchanged: the right
# pages stayed in the top 5, at the bottom.
RECALL_TOLERANCE = 0.05
MRR_TOLERANCE = 0.10
EPSILON = 1e-6  # the baseline is rounded to 6 places

RECORD_COMMAND = "python -m eval.gate record (from backend/, with the eval Gemini key), then python -m eval.gate baseline"


class GateError(RuntimeError):
    """The gate can't give a verdict. Not an EmbeddingError: retrieval turns that into keyword-only search, and
    the gate would then measure the fallback."""


class ReplayEmbeddings(EmbeddingService):
    """Recorded vectors only; it holds no Gemini client, so it can't reach the network."""

    def __init__(self, vectors: Dict[str, np.ndarray]) -> None:
        self.model_name = EMBEDDING_MODEL
        self.dimension = EMBEDDING_DIM
        self.vectors = vectors

    def embed_texts(self, texts: List[str]) -> np.ndarray:
        keys = [embedding_key(self.model_name, self.dimension, t) for t in texts]
        missing = [t for t, key in zip(texts, keys) if key not in self.vectors]
        if missing:
            raise GateError(
                f"no recorded vector for {len(missing)} of {len(texts)} text(s), e.g. {missing[0][:80]!r}. The chunking, "
                f"the query preprocessing, the embedding model or the gate's own files changed. If on purpose: {RECORD_COMMAND}."
            )
        return np.stack([self.vectors[key] for key in keys])


class RecordingEmbeddings(EmbeddingService):
    """Passes texts to a live (cached) embedder and keeps exactly the vectors one gate run uses."""

    def __init__(self, inner: EmbeddingService) -> None:
        self.model_name = inner.model_name
        self.dimension = inner.dimension
        self.inner = inner
        self.vectors: Dict[str, np.ndarray] = {}

    def embed_texts(self, texts: List[str]) -> np.ndarray:
        result = self.inner.embed_texts(texts)
        for text, vector in zip(texts, result):
            self.vectors[embedding_key(self.model_name, self.dimension, text)] = vector
        return result


def save_vectors(vectors: Dict[str, np.ndarray], path: Path = VECTORS_PATH) -> None:
    keys = sorted(vectors)
    np.savez_compressed(path, keys=np.array(keys), vectors=np.stack([vectors[k] for k in keys]).astype(np.float16))


def load_vectors(path: Path = VECTORS_PATH) -> Dict[str, np.ndarray]:
    if not path.exists():
        raise GateError(f"{path.name} is missing: {RECORD_COMMAND}")
    with np.load(path, allow_pickle=False) as data:
        # float16 on disk (the precision halfvec stores); re-normalized, as EmbeddingService returns them.
        vectors = data["vectors"].astype(np.float32)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        return dict(zip((str(k) for k in data["keys"]), vectors))


def build_corpus_dir(target: Path, corpus_path: Path = CORPUS_PATH) -> None:
    """Each corpus line becomes a one-page PDF, so the gate also covers the PDF parser."""
    for line in corpus_path.read_text(encoding="utf-8").splitlines():
        page = json.loads(line)
        (target / page["file_name"]).write_bytes(build_pdf(textwrap.wrap(page["text"], PDF_LINE_CHARS)))
    write_manifest(target)


@dataclass(frozen=True)
class QuestionScore:
    id: str
    question: str
    recall_at_5: float
    mrr_at_5: float
    missing: List[str]


@dataclass(frozen=True)
class GateResult:
    questions: List[QuestionScore]

    @property
    def recall_at_5(self) -> float:
        return fmean(q.recall_at_5 for q in self.questions)

    @property
    def mrr_at_5(self) -> float:
        return fmean(q.mrr_at_5 for q in self.questions)


class ReversedVectorSearch:
    """B8 on purpose: hands fusion a distance (squared L2) where it expects a similarity, so the worst vector
    candidates rank first."""

    def __init__(self, inner: ChunkSearch) -> None:
        self.inner = inner

    def search(
        self, query_embedding: Optional[np.ndarray], keyword_query: str, user_id: str, top_k: int, scope: DocumentScope,
    ) -> Candidates:
        found = self.inner.search(query_embedding, keyword_query, user_id, top_k, scope)
        for hit in found.vector:
            hit["score"] = 2 * (1 - hit["score"])
        return found

    def vector_only(
        self, query_embedding: np.ndarray, user_id: str, top_k: int, metadata_filter: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError("the gate only runs hybrid_retrieve")


def evaluate(
    embeddings: EmbeddingService,
    session_factory: Optional[sessionmaker] = None,
    *,
    top_k: int = SERVED_TOP_K,
    rerank_top_k: int = RERANK_TOP_K,
    reverse_vector_scores: bool = False,
) -> GateResult:
    """The defaults are production's values; only ``known_breaks`` passes others."""
    questions: Sequence[EvalQuestion] = load_questions(QUESTIONS_PATH)
    with tempfile.TemporaryDirectory(prefix="rag-gate-") as tmp:
        build_corpus_dir(Path(tmp))
        corpus = index_corpus(embeddings, Path(tmp), session_factory, user_email=GATE_USER_EMAIL)
    problems = problems_against_corpus(questions, corpus.page_texts())
    if problems:
        raise GateError("the gate's questions don't match its corpus: " + "; ".join(problems))
    service = build_retrieval_service(CONFIGS["baseline"], corpus)
    if reverse_vector_scores:
        service.chunk_search = ReversedVectorSearch(service.chunk_search)
    scores: List[QuestionScore] = []
    for q in questions:
        served = service.hybrid_retrieve(
            q.question, corpus.user_id, doc_version=0, scope=DocumentScope.all(),
            top_k=top_k, rerank_top_k=rerank_top_k,
        )
        pages = [page_key(r) for r in served["results"]]
        found = set(pages[:METRIC_K])
        scores.append(QuestionScore(
            q.id, q.question,
            metrics.recall_at_k(pages, q.relevant_keys, METRIC_K),
            metrics.reciprocal_rank(pages, q.relevant_keys, METRIC_K),
            sorted(name for name, page in q.relevant_keys if (name, page) not in found),
        ))
    return GateResult(scores)


def known_breaks(embeddings: EmbeddingService, session_factory: Optional[sessionmaker] = None) -> Dict[str, GateResult]:
    """Retrieval broken on purpose, three ways. A question set that doesn't fail all of them isn't a gate."""
    return {
        "CHAT_TOP_K = 2": evaluate(embeddings, session_factory, top_k=2),
        "RERANK_TOP_K = 2": evaluate(embeddings, session_factory, rerank_top_k=2),
        "vector scores reversed (B8)": evaluate(embeddings, session_factory, reverse_vector_scores=True),
    }


def baseline_of(result: GateResult) -> Dict[str, Any]:
    return {
        "recall_at_5": round(result.recall_at_5, 6),
        "mrr_at_5": round(result.mrr_at_5, 6),
        "questions": {q.id: round(q.recall_at_5, 6) for q in result.questions},
    }


Verdict = Literal["pass", "stale", "fail"]


def verdict(result: GateResult, baseline: Dict[str, Any]) -> Verdict:
    """``fail`` if either metric lost more than its tolerance. ``stale``: Recall@5 is better than the baseline. It
    passes, but until the baseline is raised a later PR could lose the gain unnoticed."""
    if {q.id for q in result.questions} != set(baseline["questions"]):
        raise GateError("the baseline was made for other questions: python -m eval.gate baseline")
    recall_change = result.recall_at_5 - float(baseline["recall_at_5"])
    mrr_change = result.mrr_at_5 - float(baseline["mrr_at_5"])
    if recall_change < -RECALL_TOLERANCE - EPSILON or mrr_change < -MRR_TOLERANCE - EPSILON:
        return "fail"
    return "stale" if recall_change > EPSILON else "pass"


def render(result: GateResult, baseline: Dict[str, Any], outcome: Verdict) -> str:
    lines = [
        f"### Retrieval gate: {'FAIL' if outcome == 'fail' else 'pass'}",
        "",
        "| Metric | Baseline | This run | Blocks below |",
        "|---|---|---|---|",
        f"| Recall@5 | {baseline['recall_at_5']:.3f} | {result.recall_at_5:.3f} | "
        f"{baseline['recall_at_5'] - RECALL_TOLERANCE:.3f} |",
        f"| MRR@5 | {baseline['mrr_at_5']:.3f} | {result.mrr_at_5:.3f} | {baseline['mrr_at_5'] - MRR_TOLERANCE:.3f} |",
        "",
    ]
    changed = [q for q in result.questions if abs(q.recall_at_5 - baseline["questions"][q.id]) > 1e-6]
    if changed:
        lines += ["| Question | Recall before | Now | Pages missing now |", "|---|---|---|---|"]
        lines += [
            f"| {q.id}: {q.question} | {baseline['questions'][q.id]:.2f} | {q.recall_at_5:.2f} | {', '.join(q.missing) or '-'} |"
            for q in changed
        ]
        lines.append("")
    if outcome == "fail":
        lines += ["If the loss is intended, run `python -m eval.gate baseline` and commit the new baseline with the reason.", ""]
    return "\n".join(lines)
