"""python -m eval.confidence_fit [--from <signals.json>]   (run from backend/, Day 26, B2 / Decision 7)

Does a raw retrieval signal say whether the documents hold the answer? For every retrieval_v1 question (the
fit set) and every golden_v1 item (held out), it records the raw signals of the chat's own retrieval
(confidence.RetrievalSignals), fits a logistic regression on retrieval_v1 to "a labelled page is in the served
top 5" (negatives count as 0), and reports the AUC of each signal, of the fit and of today's heuristic on
both sets, plus the grounding bands the fitted score would give.

retrieval_v1 uses the served pass (one query, as the retrieval eval reports it); golden_v1 uses what the chat
uses: assemble_context's sub-queries, the turn's score being the maximum over them (as context_assembly takes
the maximum confidence). Only embeddings are needed, from the eval cache: with a full cache, 0 Gemini calls.
Writes results/{date}-confidence-signals.json (gitignored) and results/{date}-confidence-fit.md.
"""
import argparse
import datetime
import json
import logging
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import fmean, pstdev
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.db.scope import DocumentScope
from app.retrieval import confidence as conf
from app.retrieval.context_assembly import RERANK_TOP_K, assemble_context
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.query_decomposer import QueryDecomposer
from eval.retrieval import metrics

logger = logging.getLogger("eval.confidence_fit")

RESULTS_DIR = Path(__file__).resolve().parent / "results"
FEATURES = ("best_cosine", "best_keyword", "cosine_margin")
# Fit settings: plain gradient descent on standardised features, a small L2 penalty so 61 rows with few
# zeros can't push a weight to infinity. Deterministic (zero start), so a re-fit gives the same numbers.
L2 = 0.01
LEARNING_RATE = 0.1
ITERATIONS = 20000
# Proposed grounding thresholds on the fitted 0–100 scale (P × 100): strict when the fit says a labelled page
# is at least 70% likely to be in the top 5, loose from 30%: the names and values stay, the meaning is new.
PROPOSED_STRICT = conf.GROUNDING_STRICT_MIN
PROPOSED_LOOSE = conf.GROUNDING_LOOSE_MIN
# Golden items the owner asked about (Run A's after-check list) and today's 30.0 cluster.
WATCH = ("gs-06", "gs-09", "gs-29", "gs-33", "gs-36", "gs-40")


@dataclass
class Row:
    set: str  # retrieval_v1 | golden_v1
    id: str
    type: str
    label: Optional[int]  # 1 = a labelled page in the served top 5, 0 = a miss or a negative, None = not scored
    answerable: bool
    # The confidence the code produced at collect time (served pass for retrieval_v1, assembled for golden_v1):
    # the old heuristic in 2026-12-24-confidence-signals.json, the fitted score in later collects.
    heuristic: float
    signals: List[Dict[str, float]] = field(default_factory=list)  # one per sub-query (retrieval_v1: one)


# ---------- collect (embeddings from the eval cache) ----------

def collect() -> Tuple[List[Row], Dict[str, Any]]:
    from app.core.gemini import build_gemini_client
    from eval.golden.dataset import load_items
    from eval.retrieval.__main__ import DEFAULT_DATASET
    from eval.retrieval.configs import CONFIGS, METRIC_K, SERVED_TOP_K
    from eval.retrieval.corpus import index_corpus
    from eval.retrieval.dataset import load_questions
    from eval.retrieval.embedding_cache import CachedEmbeddingService
    from eval.retrieval.key_guard import assert_eval_key
    from eval.retrieval.rate_limit import EMBEDDING_RPM, EMBEDDING_TPM, RateLimiter
    from eval.retrieval.runner import build_retrieval_service, page_key

    assert_eval_key()
    embeddings = CachedEmbeddingService(build_gemini_client(), limiter=RateLimiter(EMBEDDING_RPM, EMBEDDING_TPM))
    rows: List[Row] = []
    try:
        corpus = index_corpus(embeddings)
        service = build_retrieval_service(CONFIGS["baseline"], corpus)
        for q in load_questions(DEFAULT_DATASET):
            served = service.hybrid_retrieve(
                q.question, corpus.user_id, doc_version=0, scope=DocumentScope.all(), top_k=SERVED_TOP_K, rerank_top_k=RERANK_TOP_K,
            )
            pages = [page_key(r) for r in served["results"]]
            label = int(metrics.hit_at_k(pages, q.relevant_keys, METRIC_K)) if q.answerable else 0
            rows.append(Row("retrieval_v1", q.id, q.type, label, q.answerable, float(served["confidence"]), [dict(served["signals"])]))
        for item in load_items():
            scope = corpus.scope(item.scope)
            served = service.hybrid_retrieve(
                item.question, corpus.user_id, doc_version=0, scope=scope, top_k=SERVED_TOP_K, rerank_top_k=RERANK_TOP_K,
            )
            pages = [page_key(r) for r in served["results"]]
            label: Optional[int] = None
            if item.scores_retrieval:
                label = int(metrics.hit_at_k(pages, item.relevant_keys, METRIC_K))
            elif not item.answerable:
                label = 0
            context = assemble_context(
                service, QueryDecomposer(), SimpleContextCompressor(),
                query=item.question, user_id=corpus.user_id, doc_version=0, top_k=SERVED_TOP_K, scope=scope,
            )
            rows.append(Row("golden_v1", item.id, item.type, label, item.answerable, float(context.confidence), list(context.signals)))
    finally:
        embeddings.close()
    return rows, {"embedding_api_calls": embeddings.api_calls, "embedding_cache_hits": embeddings.hits}


# ---------- logistic regression (plain Python, no dependency) ----------

@dataclass(frozen=True)
class Fit:
    intercept: float
    weights: Dict[str, float]  # on the raw signals, so production computes it without the training stats

    def probability(self, signals: Dict[str, float]) -> float:
        z = self.intercept + sum(self.weights[f] * signals[f] for f in self.weights)
        return 1.0 / (1.0 + math.exp(-z)) if z >= -700 else 0.0


def fit_logistic(xs: Sequence[Dict[str, float]], ys: Sequence[int], features: Sequence[str] = FEATURES) -> Fit:
    means = {f: fmean(x[f] for x in xs) for f in features}
    stds = {f: (pstdev([x[f] for x in xs]) or 1.0) for f in features}
    zs = [[(x[f] - means[f]) / stds[f] for f in features] for x in xs]
    w = [0.0] * len(features)
    b = 0.0
    n = len(zs)
    for _ in range(ITERATIONS):
        grad_w = [0.0] * len(features)
        grad_b = 0.0
        for z, y in zip(zs, ys):
            p = 1.0 / (1.0 + math.exp(-(b + sum(wi * zi for wi, zi in zip(w, z)))))
            for i, zi in enumerate(z):
                grad_w[i] += (p - y) * zi
            grad_b += p - y
        w = [wi - LEARNING_RATE * (g / n + L2 * wi) for wi, g in zip(w, grad_w)]
        b -= LEARNING_RATE * grad_b / n
    raw_w = {f: wi / stds[f] for f, wi in zip(features, w)}
    raw_b = b - sum(wi * means[f] / stds[f] for f, wi in zip(features, w))
    return Fit(raw_b, raw_w)


# ---------- scoring a row ----------

def best_subquery(row: Row) -> Dict[str, float]:
    """A raw signal of a turn with several sub-queries: the sub-query with the best cosine."""
    return max(row.signals, key=lambda s: s["best_cosine"]) if row.signals else conf.signals_from([], []).as_dict()


def raw_signal(row: Row, feature: str) -> float:
    return max((s[feature] for s in row.signals), default=0.0) if feature != "cosine_margin" else best_subquery(row)[feature]


@dataclass(frozen=True)
class Models:
    full: Fit  # cosine, ts_rank_cd, margin
    cosine: Fit  # cosine only: the guard that holds in any scope size


def fit_models(rows: Sequence[Row]) -> Models:
    xs, ys = [best_subquery(r) for r in rows], [r.label for r in rows]
    return Models(fit_logistic(xs, ys), fit_logistic(xs, ys, features=("best_cosine",)))


def _subquery_score(models: Models, s: Dict[str, float]) -> float:
    # Signals collected before Day 26's candidate count had a full top 5 (the eval corpus is large).
    return conf.combined_score(models.full.probability(s), models.cosine.probability(s), int(s.get("vector_candidates", conf.MARGIN_RANK)))


def fitted_score(models: Models, row: Row) -> float:
    """The production rule (confidence.combined_score) with these fits, for the turn: the maximum over its
    sub-queries, as context_assembly takes the maximum."""
    return max((_subquery_score(models, s) for s in row.signals), default=0.0)


def full_model_score(models: Models, row: Row) -> float:
    return max((models.full.probability(s) for s in row.signals), default=0.0) * 100


def auc_pair(rows: Sequence[Row], score: Any) -> Dict[str, Optional[float]]:
    """`hit_vs_miss`: answerable scored items only (the 0.267 definition); `hit_vs_rest`: misses and
    negatives together (the fit's target)."""
    scored = [r for r in rows if r.label is not None]
    hits = [score(r) for r in scored if r.label == 1]
    misses = [score(r) for r in scored if r.label == 0 and r.answerable]
    rest = [score(r) for r in scored if r.label == 0]
    return {"hit_vs_miss": metrics.auc(hits, misses), "hit_vs_rest": metrics.auc(hits, rest),
            "hits": len(hits), "misses": len(misses), "negatives": len(rest) - len(misses)}


def band(score: float) -> str:
    if score >= PROPOSED_STRICT:
        return "strict"
    return "loose" if score >= PROPOSED_LOOSE else "none"


def bands(rows: Sequence[Row], scores: Dict[str, float]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for b in ("strict", "loose", "none"):
        scored = [r for r in rows if r.answerable and r.label is not None and band(scores[r.id]) == b]
        out[b] = {"answerable": len(scored), "hit_rate": fmean(r.label for r in scored) if scored else None,
                  "negatives": sum(1 for r in rows if not r.answerable and band(scores[r.id]) == b)}
    return out


def leave_one_out_auc(rows: Sequence[Row]) -> Optional[float]:
    """Each retrieval_v1 row scored by a fit that never saw it: the fit set's honest AUC."""
    scored = [r for r in rows if r.label is not None]
    held: Dict[str, float] = {}
    for r in scored:
        train = [o for o in scored if o.id != r.id]
        held[r.id] = fitted_score(fit_models(train), r)
    return metrics.auc([held[r.id] for r in scored if r.label == 1], [held[r.id] for r in scored if r.label == 0])


# ---------- report ----------

def report(rows: List[Row], meta: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    train = [r for r in rows if r.set == "retrieval_v1" and r.label is not None]
    models = fit_models(train)
    summary: Dict[str, Any] = {"fit": {"full": asdict(models.full), "cosine": asdict(models.cosine)}, "meta": meta, "sets": {}}

    def formula(fit: Fit) -> str:
        return f"σ({fit.intercept:.3f} + " + " + ".join(f"{w:.3f} × {f}" for f, w in fit.weights.items()) + ")"

    lines = [
        f"# Confidence fit — {datetime.date.today().isoformat()}", "",
        "Raw retrieval signals vs \"a labelled page is in the served top 5\" (B2, Decision 7). Fitted on "
        "retrieval_v1 (negatives = 0), golden_v1 held out. AUC 0.5 = no signal; **hit vs miss** is the definition "
        "of the reports' 0.267 (answerable items only), **hit vs rest** adds the negatives (the fit's target). "
        f"Embedding API calls {meta.get('embedding_api_calls')} (cache hits {meta.get('embedding_cache_hits')}); "
        "no other Gemini call. \"At collect time\" is the confidence the code produced when the signals were "
        "collected (before Day 26's change: the old heuristic).", "",
        f"**Full model:** P_full = {formula(models.full)}", "",
        f"**Cosine-only model:** P_cosine = {formula(models.cosine)}", "",
        f"**Production rule** (`confidence.combined_score`): with ≥ {conf.MARGIN_RANK} vector candidates "
        "100 × min(P_full, P_cosine); with fewer, 70 × P_cosine (never strict). A turn takes its sub-queries' maximum.", "",
    ]
    for set_name in ("retrieval_v1", "golden_v1"):
        set_rows = [r for r in rows if r.set == set_name]
        fitted = {r.id: fitted_score(models, r) for r in set_rows}
        columns: Dict[str, Dict[str, Optional[float]]] = {"at collect time": auc_pair(set_rows, lambda r: r.heuristic)}
        for feature in FEATURES:
            columns[feature] = auc_pair(set_rows, lambda r, f=feature: raw_signal(r, f))
        columns["full model alone"] = auc_pair(set_rows, lambda r: full_model_score(models, r))
        columns["fitted"] = auc_pair(set_rows, lambda r: fitted[r.id])
        counts = columns["fitted"]
        lines += [
            f"## {set_name} ({'fit set' if set_name == 'retrieval_v1' else 'held out'}): "
            f"{counts['hits']} hits, {counts['misses']} misses, {counts['negatives']} negatives", "",
            "| Signal | AUC hit vs miss | AUC hit vs rest |", "|---|---|---|",
            *[f"| {name} | {_fmt(c['hit_vs_miss'])} | {_fmt(c['hit_vs_rest'])} |" for name, c in columns.items()],
        ]
        if set_name == "retrieval_v1":
            loo = leave_one_out_auc(set_rows)
            columns["fitted, leave-one-out"] = {"hit_vs_rest": loo}
            lines.append(f"| fitted, leave-one-out | – | {_fmt(loo)} |")
        heuristic = {r.id: r.heuristic for r in set_rows}
        lines += ["", f"Bands (strict ≥ {PROPOSED_STRICT:.0f}, loose ≥ {PROPOSED_LOOSE:.0f}):", "",
                  "| Band | at collect time: answerable (Hit@5 rate) / negatives | fitted: answerable (Hit@5 rate) / negatives |",
                  "|---|---|---|"]
        today_b, new_b = bands(set_rows, heuristic), bands(set_rows, fitted)
        for b in ("strict", "loose", "none"):
            lines.append(f"| {b} | {today_b[b]['answerable']} ({_fmt(today_b[b]['hit_rate'])}) / {today_b[b]['negatives']} | "
                         f"{new_b[b]['answerable']} ({_fmt(new_b[b]['hit_rate'])}) / {new_b[b]['negatives']} |")
        listed = [r for r in set_rows if not r.answerable or r.label == 0 or r.id in WATCH or r.heuristic == conf.GROUNDING_LOOSE_MIN]
        listed += [r for r in set_rows if r not in listed and band(fitted[r.id]) != band(r.heuristic) and r.answerable]
        lines += ["", "Negatives, misses, watched items, the 30.0 cluster and answerable items whose band changed:", "",
                  "| Item | Type | Label | At collect time | Fitted | best cosine | best ts_rank_cd | margin | sub-queries |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for r in listed:
            s = best_subquery(r)
            lines.append(
                f"| {r.id} | {r.type} | {'–' if r.label is None else r.label} | {r.heuristic:.1f} {band(r.heuristic)} | "
                f"{fitted[r.id]:.1f} {band(fitted[r.id])} | {s['best_cosine']:.3f} | {s['best_keyword']:.3f} | "
                f"{s['cosine_margin']:.3f} | {len(r.signals)} |"
            )
        small = [r.id for r in set_rows if any(int(s.get("vector_candidates", conf.MARGIN_RANK)) < conf.MARGIN_RANK for s in r.signals)]
        lines += ["", f"Turns with a sub-query under {conf.MARGIN_RANK} vector candidates (small-scope rule): "
                  + (", ".join(small) if small else "none") + ".", ""]
        summary["sets"][set_name] = {"auc": columns, "bands_today": today_b, "bands_fitted": new_b, "fitted": fitted}
    return summary, "\n".join(lines)


def _fmt(value: Optional[float], digits: int = 3) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.confidence_fit", description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="source", type=Path, help="re-fit stored signals (no database, no embeddings)")
    parser.add_argument("--label", help="suffix for the result files")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    date = datetime.date.today().isoformat() + (f"-{args.label}" if args.label else "")
    if args.source:
        payload = json.loads(args.source.read_text(encoding="utf-8"))
        rows, meta = [Row(**r) for r in payload["rows"]], payload["meta"]
    else:
        rows, meta = collect()
        signals_path = RESULTS_DIR / f"{date}-confidence-signals.json"
        signals_path.write_text(json.dumps({"meta": meta, "rows": [asdict(r) for r in rows]}, indent=1), encoding="utf-8")
        logger.info("wrote %s", signals_path)
    summary, markdown = report(rows, meta)
    md_path = RESULTS_DIR / f"{date}-confidence-fit.md"
    md_path.write_text(markdown, encoding="utf-8")
    logger.info("wrote %s; fit %s", md_path, summary["fit"])


if __name__ == "__main__":
    main()
