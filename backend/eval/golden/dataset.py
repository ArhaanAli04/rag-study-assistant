"""The golden set: one JSON object per line (Day 26, E3).

    {"id": "gs-01", "type": "single" | "conversation" | "opinion" | "negative",
     "question": "the turn that is scored",
     "history": [{"user": "...", "assistant": "..."}],      # earlier turns, scripted (Decision 2A)
     "mode": "quick" | "detailed" | "step_by_step",
     "scope": "all" | "single_doc",                          # single_doc: test_doc1.pdf alone (eval project)
     "relevant": [{"file_name": "DL_Unit5_RNN.pdf", "page": 77}],
     "expected_points": ["what a good answer must say", ...], # 1–5, judged by the coverage judge (cov-v1)
     "source": "owner_chat" | "written",                     # owner_chat: reworded from a real local chat
     "retrieval_scored": true,                               # optional; false: answered from the history,
                                                             # so no Hit / Recall / MRR (conversations only)
     "notes": "why the item is in the set"}

Unlike retrieval_v1 (generated questions, page labels only), every item here is reviewed by the owner
and says what a good answer contains. History is scripted: the earlier assistant replies are fixed text,
so every run sees the same conversation and only the scored turn varies. Negatives have no relevant
pages; their expected points describe the right behaviour (say the notes don't cover it). A released
version (golden_v1.jsonl) is never edited in place: changes go into golden_v2 so old runs stay comparable.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Literal, Set, Tuple, cast

from eval.retrieval.dataset import RelevantPage
from eval.retrieval.metrics import PageKey

ItemType = Literal["single", "conversation", "opinion", "negative"]
Mode = Literal["quick", "detailed", "step_by_step"]
ScopeName = Literal["all", "single_doc"]
Source = Literal["owner_chat", "written"]

ITEM_TYPES: Tuple[ItemType, ...] = ("single", "conversation", "opinion", "negative")
MODES: Tuple[Mode, ...] = ("quick", "detailed", "step_by_step")
SCOPES: Tuple[ScopeName, ...] = ("all", "single_doc")
SOURCES: Tuple[Source, ...] = ("owner_chat", "written")
MAX_POINTS = 5
# A run of this many words shared with a labelled page means the text was copied, not written (owner,
# Day 26: no sentence copied verbatim from the corpus). Short shared phrases ("the vanishing gradient
# problem") are fine; eight words in a row are not a coincidence.
COPIED_RUN_WORDS = 8

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "datasets" / "golden_v1.jsonl"


class GoldenDatasetError(ValueError):
    pass


@dataclass(frozen=True)
class Turn:
    user: str
    assistant: str


@dataclass(frozen=True)
class GoldenItem:
    id: str
    type: ItemType
    question: str
    history: Tuple[Turn, ...]
    mode: Mode
    scope: ScopeName
    relevant: Tuple[RelevantPage, ...]
    expected_points: Tuple[str, ...]
    source: Source
    notes: str = ""
    retrieval_scored: bool = True

    @property
    def relevant_keys(self) -> Set[PageKey]:
        return {(r.file_name, r.page) for r in self.relevant}

    @property
    def answerable(self) -> bool:
        return self.type != "negative"

    @property
    def scores_retrieval(self) -> bool:
        """Whether Hit@5 / Recall@5 / MRR@5 apply: never for a negative (nothing is relevant), nor for an
        item answered from its history (gs-25, a summary of the conversation: retrieval can't miss it)."""
        return self.answerable and self.retrieval_scored

    def recent_messages(self) -> List[Dict[str, str]]:
        """The scripted history in the shape session_service.get_recent_messages returns."""
        messages: List[Dict[str, str]] = []
        for turn in self.history:
            messages.append({"role": "user", "content": turn.user})
            messages.append({"role": "assistant", "content": turn.assistant})
        return messages


def _choice(where: str, field: str, value: object, allowed: Tuple[str, ...]) -> str:
    if value not in allowed:
        raise GoldenDatasetError(f"{where}: {field} {value!r} is not one of {', '.join(allowed)}")
    return cast(str, value)


def _flag(where: str, value: object) -> bool:
    # A JSON boolean only: "false" as a string would be truthy and silently keep the item scored.
    if not isinstance(value, bool):
        raise GoldenDatasetError(f"{where}: retrieval_scored must be true or false, not {value!r}")
    return value


def _parse(line_number: int, raw: dict) -> GoldenItem:
    where = f"line {line_number}"
    try:
        item = GoldenItem(
            id=str(raw["id"]),
            type=cast(ItemType, _choice(where, "type", raw["type"], ITEM_TYPES)),
            question=str(raw["question"]).strip(),
            history=tuple(Turn(str(t["user"]).strip(), str(t["assistant"]).strip()) for t in raw.get("history", [])),
            mode=cast(Mode, _choice(where, "mode", raw["mode"], MODES)),
            scope=cast(ScopeName, _choice(where, "scope", raw["scope"], SCOPES)),
            relevant=tuple(RelevantPage(str(r["file_name"]), int(r["page"])) for r in raw["relevant"]),
            expected_points=tuple(str(p).strip() for p in raw["expected_points"]),
            source=cast(Source, _choice(where, "source", raw["source"], SOURCES)),
            notes=str(raw.get("notes", "")),
            retrieval_scored=_flag(where, raw.get("retrieval_scored", True)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, GoldenDatasetError):
            raise
        raise GoldenDatasetError(f"{where}: malformed record ({exc})") from exc
    problems = []
    if not item.question:
        problems.append("empty question")
    if not 1 <= len(item.expected_points) <= MAX_POINTS or not all(item.expected_points):
        problems.append(f"needs 1–{MAX_POINTS} non-empty expected points")
    if item.answerable and not item.relevant:
        problems.append(f"{item.type} item without relevant pages")
    if not item.answerable and item.relevant:
        problems.append("negative item must have no relevant pages")
    if item.type == "conversation" and not item.history:
        problems.append("conversation item without history")
    if any(not t.user or not t.assistant for t in item.history):
        problems.append("history turn with an empty side")
    if not item.retrieval_scored and item.type != "conversation":
        problems.append("retrieval_scored false is only for conversation items answered from their history")
    if problems:
        raise GoldenDatasetError(f"{where} ({item.id}): " + "; ".join(problems))
    return item


def load_items(path: Path = DEFAULT_PATH) -> List[GoldenItem]:
    items: List[GoldenItem] = []
    seen: Set[str] = set()
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise GoldenDatasetError(f"line {line_number}: invalid JSON ({exc})") from exc
            item = _parse(line_number, raw)
            if item.id in seen:
                raise GoldenDatasetError(f"line {line_number}: duplicate id {item.id!r}")
            seen.add(item.id)
            items.append(item)
    if not items:
        raise GoldenDatasetError(f"{path} holds no items")
    return items


_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> List[str]:
    return _WORD.findall(text.lower())


def copied_run(text: str, source: str, n: int = COPIED_RUN_WORDS) -> str | None:
    """The first run of n words that `text` shares with `source`, or None."""
    words = _words(text)
    source_runs = {tuple(w) for w in _windows(_words(source), n)}
    for window in _windows(words, n):
        if tuple(window) in source_runs:
            return " ".join(window)
    return None


def _windows(words: List[str], n: int) -> Iterable[List[str]]:
    return (words[i:i + n] for i in range(len(words) - n + 1))


def problems_against_corpus(
    items: Iterable[GoldenItem], page_texts: Dict[PageKey, str], single_doc_file: str
) -> List[str]:
    """Labels on pages the corpus doesn't have, single_doc items labelled outside their one file, and
    any question, scripted reply or expected point that copies 8+ words from its labelled pages."""
    problems: List[str] = []
    for item in items:
        problems += [
            f"{item.id}: no page {page} in {file_name}"
            for file_name, page in sorted(item.relevant_keys, key=str) if (file_name, page) not in page_texts
        ]
        if item.scope == "single_doc":
            problems += [
                f"{item.id}: single_doc item labelled on {r.file_name}" for r in item.relevant if r.file_name != single_doc_file
            ]
        labelled = "\n".join(page_texts.get(key, "") for key in item.relevant_keys)
        texts = [("question", item.question), *(("history", t.user + " " + t.assistant) for t in item.history),
                 *(("point", p) for p in item.expected_points)]
        for kind, text in texts:
            run = copied_run(text, labelled)
            if run:
                problems.append(f"{item.id}: {kind} copies its page: {run!r}")
    return problems
