"""Day 26 (E3): the golden set's schema, its corpus checks, the committed golden_v1.jsonl, and the eval
corpus's single-document scope."""
import json
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any, Dict

import pytest

from app.db.session import SessionLocal
from app.retrieval.pg_chunk_search import PgChunkSearch
from eval.golden.__main__ import REDACTED, render_sheet
from eval.golden.dataset import (
    DEFAULT_PATH,
    GoldenDatasetError,
    copied_run,
    load_items,
    problems_against_corpus,
)
from eval.retrieval.corpus import CorpusError, index_corpus, write_manifest
from eval.retrieval.embedding_cache import CachedEmbeddingService
from tests.fakes import FakeGenaiClient

SAMPLES = Path(__file__).parent / "samples"


def _record(**overrides: Any) -> Dict[str, Any]:
    record: Dict[str, Any] = {
        "id": "gs-01", "type": "single", "question": "Why do plain RNNs forget?", "history": [],
        "mode": "quick", "scope": "all", "relevant": [{"file_name": "a.pdf", "page": 1}],
        "expected_points": ["short-term memory"], "source": "written", "notes": "",
    }
    record.update(overrides)
    return record


def _write(tmp_path: Path, *records: Dict[str, Any]) -> Path:
    path = tmp_path / "golden.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"mode": "step-by-step"}, "mode 'step-by-step' is not one of"),
        ({"scope": "project"}, "scope 'project' is not one of"),
        ({"type": "negative"}, "negative item must have no relevant pages"),
        ({"relevant": []}, "single item without relevant pages"),
        ({"type": "conversation"}, "conversation item without history"),
        ({"expected_points": []}, "needs 1–5 non-empty expected points"),
        ({"expected_points": ["a"] * 6}, "needs 1–5 non-empty expected points"),
        ({"history": [{"user": "hi", "assistant": ""}]}, "history turn with an empty side"),
        ({"source": "claude"}, "source 'claude' is not one of"),
        ({"retrieval_scored": False}, "retrieval_scored false is only for conversation items"),
        ({"retrieval_scored": "false"}, "retrieval_scored must be true or false, not 'false'"),
    ],
)
def test_malformed_items_are_refused_with_their_line(tmp_path: Path, overrides: Dict[str, Any], message: str) -> None:
    with pytest.raises(GoldenDatasetError, match=re.escape(message)):
        load_items(_write(tmp_path, _record(**overrides)))


def test_retrieval_metrics_apply_to_answerable_items_unless_answered_from_history(tmp_path: Path) -> None:
    history = [{"user": "What are the LSTM gates?", "assistant": "Forget, input and output."}]
    items = load_items(_write(
        tmp_path,
        _record(id="gs-01"),
        _record(id="gs-02", type="conversation", history=history, retrieval_scored=False),
        _record(id="gs-03", type="negative", relevant=[]),
    ))

    assert [i.scores_retrieval for i in items] == [True, False, False]
    assert items[1].answerable  # still judged for faithfulness, relevance and coverage


def test_duplicate_ids_are_refused(tmp_path: Path) -> None:
    with pytest.raises(GoldenDatasetError, match="duplicate id 'gs-01'"):
        load_items(_write(tmp_path, _record(), _record()))


def test_scripted_history_becomes_the_pipelines_recent_messages(tmp_path: Path) -> None:
    history = [{"user": "What is an LSTM?", "assistant": "A gated recurrent network."}]
    item = load_items(_write(tmp_path, _record(type="conversation", history=history, question="How does a GRU differ from it?")))[0]

    # The shape ChatPipeline passes to prepare_answer (role / content, user and assistant).
    assert item.recent_messages() == [
        {"role": "user", "content": "What is an LSTM?"},
        {"role": "assistant", "content": "A gated recurrent network."},
    ]


def test_copied_runs_are_eight_words_in_a_row_case_and_punctuation_blind() -> None:
    page = "Parameters move in the direction of the negative gradient (steepest descent)."
    assert copied_run("Each step: parameters MOVE in the direction of the negative gradient!", page) == (
        "parameters move in the direction of the negative"
    )
    assert copied_run("the negative gradient, steepest descent", page) is None  # 5 shared words


def test_corpus_problems_cover_missing_pages_scope_and_copying(tmp_path: Path) -> None:
    pages = {("a.pdf", 1): "Vanilla RNNs have difficulty in learning long sequences due to vanishing gradients.",
             ("small.pdf", 2): "Gradient descent is an optimization algorithm."}
    items = load_items(_write(
        tmp_path,
        _record(id="gs-01", question="vanilla RNNs have difficulty in learning long sequences due to what?"),
        _record(id="gs-02", relevant=[{"file_name": "a.pdf", "page": 9}]),
        _record(id="gs-03", scope="single_doc"),
        _record(id="gs-04", scope="single_doc", relevant=[{"file_name": "small.pdf", "page": 2}]),
    ))

    assert problems_against_corpus(items, pages, single_doc_file="small.pdf") == [
        "gs-01: question copies its page: 'vanilla rnns have difficulty in learning long sequences'",
        "gs-02: no page 9 in a.pdf",
        "gs-03: single_doc item labelled on a.pdf",
    ]


def test_the_committed_golden_set_has_the_agreed_mix_and_nothing_personal() -> None:
    items = load_items(DEFAULT_PATH)
    types = Counter(i.type for i in items)

    # Decision 1A (owner, Day 26): 40 items.
    assert len(items) == 40
    assert types == {"single": 22, "conversation": 6, "opinion": 4, "negative": 8}
    assert sum(1 for i in items if i.source == "owner_chat") >= 4  # owner addition 3
    assert sum(1 for i in items if i.type == "negative" and i.scope == "single_doc") >= 3  # the Day 16 case
    assert {i.mode for i in items} == {"quick", "detailed", "step_by_step"}
    assert [i.id for i in items if not i.retrieval_scored] == ["gs-25"]  # owner review: the summary turn
    assert all(i.relevant[0].file_name == "test_doc1.pdf" for i in items if i.scope == "single_doc" and i.relevant)
    raw = DEFAULT_PATH.read_text(encoding="utf-8")
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+", raw)  # no email address anywhere
    assert "Roll No" not in raw and "Batch:" not in raw  # the lab write-ups' header block stays out


def test_the_review_sheet_drops_personal_header_and_footer_lines(tmp_path: Path) -> None:
    page = "\n".join([
        "Example Engineering College, Somewhere", "Department of Data Science", "Name: A Student",
        "Batch: B1", "Roll No:07", "Date: 1/01/2025", "Morphemes are the smallest units that carry meaning.",
        "DR. A LECTURER (UNI, CITY)",
    ])
    items = load_items(_write(tmp_path, _record(relevant=[{"file_name": "a.pdf", "page": 1}])))

    sheet = render_sheet("golden_test", items, {("a.pdf", 1): page})

    assert "Morphemes are the smallest units" in sheet
    for personal in ("College", "Department of", "A Student", "B1", "Roll No", "1/01/2025", "LECTURER"):
        assert personal not in sheet
    assert sheet.count(REDACTED) == 7


def test_the_single_doc_project_searches_only_its_file_and_all_still_searches_everything(tmp_path: Path) -> None:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    shutil.copy(SAMPLES / "samples.pdf", corpus_dir / "samples.pdf")
    shutil.copy(SAMPLES / "samples.pdf", corpus_dir / "other.pdf")
    write_manifest(corpus_dir)
    embeddings = CachedEmbeddingService(FakeGenaiClient(), tmp_path / "e.sqlite")  # type: ignore[arg-type]

    corpus = index_corpus(embeddings, corpus_dir, SessionLocal, single_doc_file="samples.pdf")
    search = PgChunkSearch(SessionLocal)
    query = embeddings.embed_texts(["sample"])[0]

    single = search.search(query, "sample", corpus.user_id, 20, corpus.scope("single_doc"))
    everything = search.search(query, "sample", corpus.user_id, 20, corpus.scope("all"))
    assert {r["metadata"]["file_name"] for r in single.vector} == {"samples.pdf"}
    assert {r["metadata"]["file_name"] for r in everything.vector} == {"samples.pdf", "other.pdf"}

    without = index_corpus(embeddings, corpus_dir, SessionLocal, single_doc_file="absent.pdf")
    assert without.single_doc_project_id is None
    with pytest.raises(CorpusError, match="scope single_doc needs"):
        without.scope("single_doc")
    embeddings.close()
