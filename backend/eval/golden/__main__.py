"""python -m eval.golden check      the golden set against the indexed eval corpus (pages exist, single_doc
                                   items stay in their file, nothing copies 8+ words from its pages)
python -m eval.golden sheet      the owner's review sheet: datasets/golden_v1.sheet.md (gitignored)

Run from backend/ with EVAL_DATABASE_URL set. Both read the corpus as the last eval run indexed it: no
Gemini key, no API call.
"""
import argparse
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Sequence

from eval.golden.dataset import DEFAULT_PATH, GoldenItem, load_items, problems_against_corpus
from eval.retrieval.corpus import SINGLE_DOC_FILE, indexed_page_texts
from eval.retrieval.database import eval_session_factory
from eval.retrieval.metrics import PageKey

logger = logging.getLogger("eval.golden")

PAGE_EXCERPT_CHARS = 1500
# Header and footer lines of the course files name people and an institution (a lab write-up's
# name / batch / roll-number block, a lecturer's footer on every slide). The sheet quotes pages, and
# nothing personal goes into it (owner, Day 26), so such lines are dropped by shape, never by name.
PERSONAL_LINE = re.compile(
    r"^\s*(name|roll\s*no|batch|sem|date|subject)\s*:|college|university|institute|department of|^\s*dr\.\s",
    re.IGNORECASE,
)
REDACTED = "[personal header line removed]"


def redact(text: str) -> str:
    return "\n".join(REDACTED if PERSONAL_LINE.search(line) else line for line in text.splitlines())

SHEET_HEADER = """# Golden set review — {name}

{n} items. For each one, check: **(1)** the question is worded like a student would ask it and copies no
sentence from the pages; **(2)** the labelled pages really answer it (negatives: nothing in scope does);
**(3)** the expected points are what a good answer must say, all supported by those pages, none missing,
none optional; **(4)** the mode and scope fit. Scripted history (earlier turns) is fixed text every run
sees, so it must be correct too.

Reply in chat, one line per item you want changed: `gs-NN: ok` is the default and needn't be written;
`gs-NN: <change>` (reword, add / drop a point, a page) or `gs-NN: drop`. I apply them, re-run
`python -m eval.golden check`, and the set is released as golden_v1 (never edited after its first run).

Mix: {mix}

"""


def _mix(items: Sequence[GoldenItem]) -> str:
    parts = []
    for name, values in (
        ("type", [i.type for i in items]), ("mode", [i.mode for i in items]),
        ("scope", [i.scope for i in items]), ("source", [i.source for i in items]),
        ("multi-turn", ["yes" if i.history else "no" for i in items]),
        ("file", [r.file_name for i in items for r in i.relevant[:1]]),
    ):
        parts.append(f"{name} " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(values).items())))
    return "; ".join(parts)


def render_sheet(name: str, items: Sequence[GoldenItem], page_texts: Dict[PageKey, str]) -> str:
    lines = [SHEET_HEADER.format(name=name, n=len(items), mix=_mix(items))]
    for item in items:
        lines += [
            f"## {item.id} — {item.type}, {item.mode}, scope {item.scope}, source {item.source}"
            + ("" if item.retrieval_scored else ", retrieval not scored"),
            "",
        ]
        for number, turn in enumerate(item.history, start=1):
            lines += [f"> **Turn {number}, student:** {turn.user}", ">", f"> **Turn {number}, assistant (scripted):** {turn.assistant}", ""]
        lines += [f"**Question (scored):** {item.question}", "", "**Expected points:**", ""]
        lines += [f"{n}. {point}" for n, point in enumerate(item.expected_points, start=1)]
        lines.append("")
        if item.notes:
            lines += [f"*Notes:* {item.notes}", ""]
        if item.relevant:
            lines += ["<details><summary>Labelled pages (indexed text)</summary>", ""]
            for page in item.relevant:
                text = redact(page_texts.get((page.file_name, page.page), "(page missing from the corpus)"))
                excerpt = text if len(text) <= PAGE_EXCERPT_CHARS else text[:PAGE_EXCERPT_CHARS] + " …"
                lines += [f"**{page.file_name}, page {page.page}**", "", "```text", excerpt, "```", ""]
            lines += ["</details>", ""]
        else:
            lines += ["*No labelled pages: nothing in scope should answer it.*", ""]
        lines += ["---", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.golden", description="Golden eval set (E3)")
    parser.add_argument("step", choices=["check", "sheet"])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_PATH)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    items = load_items(args.dataset)
    page_texts = indexed_page_texts(eval_session_factory())
    problems: List[str] = problems_against_corpus(items, page_texts, SINGLE_DOC_FILE)
    if args.step == "check":
        if problems:
            raise SystemExit(f"{args.dataset.name}: {len(problems)} problem(s):\n  " + "\n  ".join(problems))
        logger.info("%s: %d items, no problems (%s)", args.dataset.name, len(items), _mix(items))
        return

    if problems:
        logger.warning("the sheet lists items with problems; run check:\n  %s", "\n  ".join(problems))
    stem = args.dataset.name.removesuffix(".jsonl")
    sheet = args.dataset.with_name(f"{stem}.sheet.md")
    sheet.write_text(render_sheet(stem, items, page_texts), encoding="utf-8")
    logger.info("wrote %s", sheet)


if __name__ == "__main__":
    main()
