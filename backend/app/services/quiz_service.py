"""Quiz generation: one Gemini prompt, from general knowledge or from a project's passages (Day 20).

Without a project the quiz is written from the topic alone, as before. With one, it is written only from
that project's passages (Decision 3A): they are retrieved within the project, fenced in the user turn as
untrusted material (G5), and returned as the quiz's sources. Nothing is persisted (Day 46 rebuilds
quizzes with per-question citations).

Day 25: the wording is the managed prompts `quiz` and `quiz-project-rules` (generation/prompt_specs.py),
and each quiz is one small trace (`quiz` → `generation`, counts only) so the generation links its prompt
version.
"""
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.core.prompts import Prompts, ResolvedPrompt
from app.core.tracing import NOOP_TRACER, Span, Tracer, UsageSink, child_span, usage_span_fields
from app.db.scope import DocumentScope
from app.generation import prompt_specs
from app.generation.llm_client import LLMClient
from app.generation.prompt_specs import QUIZ, QUIZ_PROJECT_RULES, REPO_PROMPTS
from app.retrieval.retrieval_service import RetrievalService

# Enough material for 10 questions without filling the prompt with marginal passages.
QUIZ_PASSAGES = 8
PASSAGES_OPEN = "<<<COURSE_PASSAGES"
PASSAGES_CLOSE = "COURSE_PASSAGES>>>"
# What the model answers when the nearest passages are not about the topic: vector search always
# returns the closest chunks, even for a topic the course never covers (Day 17's off-topic maps).
# The wording that asks for it is in the `quiz-project-rules` prompt, whose contract keeps it.
NOT_COVERED = prompt_specs.NOT_COVERED


class NoQuizContext(Exception):
    """The project has nothing on the topic; no quiz is written."""


@dataclass(frozen=True)
class QuizSource:
    file_name: str
    pages: List[int]


@dataclass(frozen=True)
class ProjectQuiz:
    text: str
    sources: List[QuizSource]


def build_quiz_prompt(
    topic: str, num_questions: int, difficulty: str, include_answers: bool, prompt: Optional[ResolvedPrompt] = None,
) -> str:
    """The general quiz prompt. ``prompt``: the managed `quiz` version (Day 25); None = the repo copy."""
    return prompt_specs.quiz_prompt(prompt or REPO_PROMPTS.get(QUIZ), topic, num_questions, difficulty, include_answers)


def _page_number(page: Any) -> int | None:
    try:
        return int(page)
    except (TypeError, ValueError):
        return None


def _passage_label(metadata: Dict[str, Any]) -> str:
    file_name = metadata.get("file_name") or "Unknown document"
    page = metadata.get("page_num")
    return f"{file_name} — p. {page}" if page is not None else file_name


def build_project_quiz_prompt(
    topic: str,
    num_questions: int,
    difficulty: str,
    include_answers: bool,
    passages: List[Dict[str, Any]],
    prompt: Optional[ResolvedPrompt] = None,
    rules_prompt: Optional[ResolvedPrompt] = None,
) -> str:
    """The general prompt (same format rules, so QuizDisplay parses both alike) plus the source rules
    and the fenced passages. Passage text comes from uploaded files, so the fence markers are removed
    from it: a passage can't close the block early and pose as instructions. The fence stays in code,
    not in a managed prompt: it is a security boundary, not wording."""
    blocks = []
    for number, passage in enumerate(passages, start=1):
        text = str(passage.get("text", "")).replace(PASSAGES_OPEN, "").replace(PASSAGES_CLOSE, "").strip()
        blocks.append(f"[{number}] {_passage_label(passage.get('metadata', {}))}\n{text}")
    rules = prompt_specs.project_quiz_rules(rules_prompt or REPO_PROMPTS.get(QUIZ_PROJECT_RULES), topic, num_questions)
    return (
        build_quiz_prompt(topic, num_questions, difficulty, include_answers, prompt)
        + f"\n\n{rules}\n\n"
        + f"{PASSAGES_OPEN}\n" + "\n\n".join(blocks) + f"\n{PASSAGES_CLOSE}"
    )


def quiz_sources(passages: List[Dict[str, Any]]) -> List[QuizSource]:
    """Each file once, in the order retrieval ranked it, with its pages ascending."""
    pages_by_file: Dict[str, set[int]] = {}
    for passage in passages:
        metadata = passage.get("metadata", {})
        file_name = metadata.get("file_name")
        if not file_name:
            continue
        pages = pages_by_file.setdefault(file_name, set())  # a page-less chunk (DOCX) still names its file
        page = _page_number(metadata.get("page_num"))
        if page is not None:
            pages.add(page)
    return [QuizSource(file_name=name, pages=sorted(pages)) for name, pages in pages_by_file.items()]


def _generate(
    llm_client: LLMClient, root: Span, *, call: str, prompt_text: str, prompts: List[ResolvedPrompt],
) -> str:
    """One quiz call as a generation span linked to the `quiz` prompt version (the first of ``prompts``).
    Counts only: a project quiz's prompt and reply hold document text."""
    metadata: Dict[str, Any] = {"prompt_chars": len(prompt_text)}
    for prompt in prompts:
        metadata.update({f"{prompt.name}.{key}": value for key, value in prompt.span_metadata().items()})
    with child_span(
        root, "generation", as_type="generation", model=llm_client.model_name, metadata=metadata,
        prompt=prompts[0].link,
    ) as span:
        usage = UsageSink()
        text = llm_client.generate_answer({"current_user_text": prompt_text, "contents": []}, usage=usage, call=call)
        span.update(**usage_span_fields(usage))
        span.update(output={"answer_chars": len(text)})
    return text


def generate_quiz_text(
    llm_client: LLMClient,
    topic: str,
    num_questions: int,
    difficulty: str,
    include_answers: bool,
    *,
    user_id: int,
    prompts: Prompts = REPO_PROMPTS,
    tracer: Tracer = NOOP_TRACER,
) -> str:
    """Plain quiz text from Gemini. Raises RuntimeError when the LLM call fails (retries exhausted
    or the circuit breaker is open); the route turns that into a 503."""
    prompt = prompts.get(QUIZ)
    with tracer.trace_attributes(user_id=str(user_id), tags=["quiz"]):
        with tracer.span(
            "quiz", as_type="chain", input=tracer.content(topic),
            metadata={"difficulty": difficulty, "num_questions": num_questions, "project": False},
        ) as root:
            prompt_text = build_quiz_prompt(topic, num_questions, difficulty, include_answers, prompt)
            return _generate(llm_client, root, call="quiz", prompt_text=prompt_text, prompts=[prompt])


def generate_project_quiz(
    llm_client: LLMClient,
    retrieval_service: RetrievalService,
    *,
    user_id: int,
    doc_version: int,
    project_id: int,
    project_name: str,
    topic: str,
    num_questions: int,
    difficulty: str,
    include_answers: bool,
    prompts: Prompts = REPO_PROMPTS,
    tracer: Tracer = NOOP_TRACER,
) -> ProjectQuiz:
    """A quiz written only from the project's passages (the caller has checked the project is the
    user's). Raises NoQuizContext when retrieval finds nothing or the model says the passages don't
    cover the topic (no LLM call in the first case), and RuntimeError when the LLM call fails."""
    prompt, rules_prompt = prompts.get(QUIZ), prompts.get(QUIZ_PROJECT_RULES)
    with tracer.trace_attributes(user_id=str(user_id), tags=["quiz"]):
        with tracer.span(
            "quiz", as_type="chain", input=tracer.content(topic),
            metadata={"difficulty": difficulty, "num_questions": num_questions, "project": True},
        ) as root:
            result = retrieval_service.hybrid_retrieve(
                query=topic,
                user_id=str(user_id),
                doc_version=doc_version,
                scope=DocumentScope.project(project_id),
                top_k=QUIZ_PASSAGES,
                rerank_top_k=QUIZ_PASSAGES,
                include_web=False,
            )
            # include_web=False already keeps web chunks out; a project quiz must never cite one, so it is
            # checked again here rather than trusted.
            passages = [
                r for r in result.get("results", [])
                if r.get("metadata", {}).get("source_type", "local") != "web"
            ]
            root.update(metadata={"passages": len(passages)})
            if not passages:
                root.update(level="WARNING", status_message="no passages found")
                raise NoQuizContext(f"No passages in {project_name}'s files match this topic. Try another topic.")

            prompt_text = build_project_quiz_prompt(
                topic, num_questions, difficulty, include_answers, passages, prompt, rules_prompt,
            )
            text = _generate(
                llm_client, root, call="project_quiz", prompt_text=prompt_text, prompts=[prompt, rules_prompt],
            )
            if text.strip().upper().startswith(NOT_COVERED):
                root.update(level="WARNING", status_message="not covered")
                raise NoQuizContext(
                    f"{project_name}'s files don't seem to cover '{topic}'. Try another topic, or use General knowledge."
                )
            return ProjectQuiz(text=text, sources=quiz_sources(passages))
