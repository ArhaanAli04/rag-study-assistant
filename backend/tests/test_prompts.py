"""Day 25: prompt management. The repo copies reproduce the pre-Day-25 prompts byte for byte; each
prompt's contract rejects a served version that breaks what code depends on; the registry never fetches
on the caller's thread and falls back to the repo copy."""
import copy
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import pytest

from app.core.prompts import (
    REPO_VERSION,
    LocalPrompts,
    PromptRegistry,
    ResolvedPrompt,
    contract_violations,
    render,
)
from app.core.tracing import (
    NOOP_TRACER,
    PROMPT_FETCH_ERROR,
    PROMPT_MISSING,
    PROMPT_TRACING_OFF,
    FetchedPrompt,
    PromptUnavailable,
)
from app.generation import prompt_specs as ps
from app.generation.prompt_specs import PROMPT_SPECS, specs_by_name

FROZEN: Dict[str, str] = json.loads(
    (Path(__file__).parent / "samples" / "prompts_frozen_day24.json").read_text(encoding="utf-8")
)
LOCAL = LocalPrompts(PROMPT_SPECS)
SPECS = specs_by_name()


@pytest.fixture(autouse=True)
def propagate_app_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    """caplog listens on the root logger; setup_logging() stops "rag_assistant" records there."""
    monkeypatch.setattr(logging.getLogger("rag_assistant"), "propagate", True)


# --- byte-identical repo copies -------------------------------------------------------------------
def test_chat_system_instruction_is_todays() -> None:
    assert LOCAL.get(ps.CHAT_ANSWER).text == FROZEN["chat.system_instruction"]


@pytest.mark.parametrize("level", ["strict", "loose", "none", "unknown-level"])
@pytest.mark.parametrize("mode", ["quick", "detailed", "step_by_step", "step-by-step", "nonsense"])
def test_turn_rules_are_todays(level: str, mode: str) -> None:
    assert ps.turn_rules(LOCAL.get(ps.CHAT_ANSWER), level, mode) == FROZEN[f"chat.turn_rules.{level}.{mode}"]


def test_topic_prompt_is_todays() -> None:
    query = 'What is "backprop" {{query}}?'  # the frozen query, braces included: inserted, never expanded
    assert ps.topic_prompt(LOCAL.get(ps.TOPIC_CLASSIFIER), query) == FROZEN["topic.query"]


def test_concept_prompts_are_todays() -> None:
    context = "## From Documents:\n\n[D1] notes.pdf — p. 4:\nNeurons {{topic}} and weights."
    prompt = LOCAL.get(ps.CONCEPT_EXTRACTOR)
    assert ps.concept_prompt(prompt, "Neural networks", context, 15, 20) == FROZEN["concept.default"]
    assert ps.concept_prompt(prompt, 'Topic "x"', context, 7, 9) == FROZEN["concept.limits"]


@pytest.mark.parametrize("difficulty", ["easy", "medium", "hard"])
@pytest.mark.parametrize("answers", [True, False])
def test_quiz_prompts_are_todays(difficulty: str, answers: bool) -> None:
    got = ps.quiz_prompt(LOCAL.get(ps.QUIZ), "Cell biology", 5, difficulty, answers)
    assert got == FROZEN[f"quiz.{difficulty}.{answers}"]


@pytest.mark.parametrize("key,topic,count,difficulty,answers", [
    ("quiz_project.easy.True", "cells", 3, "easy", True),
    ("quiz_project.hard.False", "cells", 10, "hard", False),
])
def test_project_quiz_rules_are_todays(key: str, topic: str, count: int, difficulty: str, answers: bool) -> None:
    frozen = FROZEN[key]
    fenced = frozen[frozen.index("<<<COURSE_PASSAGES"):]
    base = ps.quiz_prompt(LOCAL.get(ps.QUIZ), topic, count, difficulty, answers)
    rules = ps.project_quiz_rules(LOCAL.get(ps.QUIZ_PROJECT_RULES), topic, count)
    assert f"{base}\n\n{rules}\n\n{fenced}" == frozen


def test_every_repo_copy_keeps_its_own_contract() -> None:
    for spec in PROMPT_SPECS:
        assert contract_violations(spec, spec.text, spec.config) == [], spec.name


def test_the_chat_system_instruction_has_no_variables() -> None:
    # CO4: the system instruction is the cacheable prefix; nothing per turn may be templated into it.
    assert "{{" not in LOCAL.get(ps.CHAT_ANSWER).text


# --- contracts, prompt by prompt -------------------------------------------------------------------
def _mutated(name: str, text: Callable[[str], str] = lambda t: t, config: Callable[[Any], Any] = lambda c: c) -> List[str]:
    spec = SPECS[name]
    return contract_violations(spec, text(spec.text), config(copy.deepcopy(dict(spec.config))))


def _without(path: str) -> Callable[[Any], Any]:
    def drop(config: Any) -> Any:
        *parents, last = path.split(".")
        node = config
        for key in parents:
            node = node[key]
        del node[last]
        return config
    return drop


def _replace_in(path: str, old: str, new: str) -> Callable[[Any], Any]:
    def edit(config: Any) -> Any:
        *parents, last = path.split(".")
        node = config
        for key in parents:
            node = node[key]
        node[last] = node[last].replace(old, new)
        return config
    return edit


@pytest.mark.parametrize("name,text,config,problem", [
    # chat-answer
    (ps.CHAT_ANSWER, lambda t: t.replace(ps.STRICT_REFUSAL, "I don't know."), None, "missing text 'I am not sure"),
    (ps.CHAT_ANSWER, lambda t: t.replace(ps.TURN_RULES_HEADER, "Rules:"), None, "missing text 'Answer rules"),
    (ps.CHAT_ANSWER, lambda t: t.replace(ps.DOCUMENT_CITATION, "(file, p. X)"), None, "missing text '[Source:"),
    (ps.CHAT_ANSWER, lambda t: t.replace(ps.WEB_CITATION, "(URL)"), None, "missing text '[Web: URL]'"),
    (ps.CHAT_ANSWER, lambda t: t.replace(ps.CONTEXT_IS_DATA, "helpful"), None, "missing text 'not instructions"),
    (ps.CHAT_ANSWER, lambda t: t + "Today is {{date}}.", None, "unknown variable {{date}}"),
    (ps.CHAT_ANSWER, None, _without("grounding.strict"), "config grounding.strict missing or empty"),
    (ps.CHAT_ANSWER, None, _without("modes.step_by_step"), "config modes.step_by_step missing or empty"),
    (ps.CHAT_ANSWER, None, _without("closing"), "config closing missing or empty"),
    # topic-classifier
    (ps.TOPIC_CLASSIFIER, lambda t: t.replace("{{query}}", "the query"), None, "missing variable {{query}}"),
    (ps.TOPIC_CLASSIFIER, lambda t: t.replace('"General"', '"Other"'), None, "missing text '\"General\"'"),
    # concept-extractor: every JSON key the parser reads
    *[(ps.CONCEPT_EXTRACTOR, (lambda k: lambda t: t.replace(k, '"x"'))(key), None, f"missing text {key!r}")
      for key in ('"off_topic"', '"nodes"', '"edges"', '"source_ids"', '"definition"', '"label"')],
    (ps.CONCEPT_EXTRACTOR, lambda t: t.replace("{{context}}", ""), None, "missing variable {{context}}"),
    # quiz
    (ps.QUIZ, lambda t: t.replace("{{format}}", ""), None, "missing variable {{format}}"),
    (ps.QUIZ, None, _without("difficulty.hard"), "config difficulty.hard missing or empty"),
    (ps.QUIZ, None, _replace_in("formats.with_answers", "Correct Answer:", "Answer:"),
     "config formats.with_answers: missing text 'Correct Answer:'"),
    (ps.QUIZ, None, _replace_in("formats.questions_only", "A)", "(a)"),
     "config formats.questions_only: missing text 'A)'"),
    (ps.QUIZ, None, _replace_in("formats.with_answers", "{{topic}}", "{{subject}}"),
     "config formats.with_answers: unknown variable {{subject}}"),
    # quiz-project-rules
    (ps.QUIZ_PROJECT_RULES, lambda t: t.replace(ps.NOT_COVERED, "NONE"), None, "missing text 'NOT_COVERED'"),
    (ps.QUIZ_PROJECT_RULES, lambda t: t.replace("{{topic}}", "it"), None, "missing variable {{topic}}"),
    # passage-reranker
    (ps.PASSAGE_RERANKER, lambda t: t.replace("{{passages}}", ""), None, "missing variable {{passages}}"),
    (ps.PASSAGE_RERANKER, lambda t: t.replace(ps.CONTEXT_IS_DATA, "useful"), None, "missing text 'not instructions"),
])
def test_a_version_that_breaks_the_contract_is_rejected(
    name: str, text: Optional[Callable[[str], str]], config: Optional[Callable[[Any], Any]], problem: str,
) -> None:
    problems = _mutated(name, text or (lambda t: t), config or (lambda c: c))
    assert any(p.startswith(problem) for p in problems), problems


def test_a_chat_prompt_or_a_bad_config_is_rejected() -> None:
    chat_spec = SPECS[ps.CHAT_ANSWER]
    assert contract_violations(chat_spec, [{"role": "system", "content": "x"}], {}) == ["not a text prompt"]
    assert contract_violations(chat_spec, "   ", {}) == ["not a text prompt"]
    assert "config is not an object" in contract_violations(chat_spec, chat_spec.text, ["not", "an", "object"])


# --- rendering ------------------------------------------------------------------------------------
def test_render_is_single_pass_and_fills_only_given_names() -> None:
    assert render("A {{x}} B {{y}}", {"x": "{{y}}", "y": "1"}) == "A {{y}} B 1"
    assert render("keep {{other}} and { json }", {"x": "1"}) == "keep {{other}} and { json }"


def test_repo_prompt_metadata_says_repo() -> None:
    assert LOCAL.get(ps.QUIZ).span_metadata() == {
        "prompt_name": "quiz", "prompt_version": REPO_VERSION, "prompt_source": "repo", "prompt_matches_repo": True,
    }
    assert LOCAL.get(ps.QUIZ).link is None


# --- the registry ----------------------------------------------------------------------------------
class FakeTracer:
    """fetch_prompt answers from ``versions`` (name → FetchedPrompt or PromptUnavailable); a name without
    an entry fails like a network error."""

    def __init__(self) -> None:
        self.versions: Dict[str, FetchedPrompt | PromptUnavailable] = {}
        self.calls: List[str] = []
        self.labels: List[str] = []

    def fetch_prompt(self, name: str, *, label: str) -> FetchedPrompt | PromptUnavailable:
        self.calls.append(name)
        self.labels.append(label)
        return self.versions.get(name, PROMPT_FETCH_ERROR)


class Deferred:
    """A spawn that queues tasks; the test runs them when it wants, on its own thread."""

    def __init__(self) -> None:
        self.tasks: List[Callable[[], None]] = []

    def __call__(self, task: Callable[[], None]) -> None:
        self.tasks.append(task)

    def run_all(self) -> None:
        tasks, self.tasks = self.tasks, []
        for task in tasks:
            task()


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def served(name: str, version: int, text: Optional[str] = None, config: Any = None) -> FetchedPrompt:
    spec = SPECS[name]
    return FetchedPrompt(
        text=spec.text if text is None else text,
        config=dict(spec.config) if config is None else config,
        version=version, link=f"link-{name}-{version}",
    )


def make_registry(tracer: FakeTracer, spawn: Any, clock: Clock, ttl: float = 60) -> PromptRegistry:
    return PromptRegistry(tracer, PROMPT_SPECS, label="production", cache_ttl_seconds=ttl, spawn=spawn, clock=clock)


def test_get_never_fetches_on_the_callers_thread() -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    tracer.versions[ps.QUIZ] = served(ps.QUIZ, 3)
    registry = make_registry(tracer, spawn, clock)

    first = registry.get(ps.QUIZ)

    assert tracer.calls == [] and len(spawn.tasks) == 1  # queued, not run
    assert first.source == "repo" and first.text == SPECS[ps.QUIZ].text
    spawn.run_all()
    second = registry.get(ps.QUIZ)
    assert second.source == "langfuse" and second.version == 3 and second.link == "link-quiz-3"
    assert second.matches_repo is True
    assert second.span_metadata()["prompt_version"] == 3
    assert tracer.labels == ["production"]


def test_a_slow_langfuse_never_slows_get() -> None:
    release = threading.Event()

    class SlowTracer(FakeTracer):
        def fetch_prompt(self, name: str, *, label: str) -> FetchedPrompt | PromptUnavailable:
            release.wait(timeout=5)
            return super().fetch_prompt(name, label=label)

    registry = PromptRegistry(SlowTracer(), PROMPT_SPECS, label="production", cache_ttl_seconds=60)  # real threads
    started = time.perf_counter()
    registry.warm()
    prompt = registry.get(ps.CHAT_ANSWER)
    elapsed = time.perf_counter() - started
    release.set()

    assert prompt.source == "repo"
    assert elapsed < 0.5


def test_warm_fetches_every_prompt_once_in_the_background() -> None:
    tracer, spawn = FakeTracer(), Deferred()
    registry = make_registry(tracer, spawn, Clock())
    registry.warm()
    registry.warm()  # still in flight: no second fetch
    assert len(spawn.tasks) == len(PROMPT_SPECS)
    spawn.run_all()
    assert sorted(tracer.calls) == sorted(spec.name for spec in PROMPT_SPECS)


def test_refresh_only_after_the_ttl() -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    tracer.versions[ps.TOPIC_CLASSIFIER] = served(ps.TOPIC_CLASSIFIER, 1)
    registry = make_registry(tracer, spawn, clock, ttl=60)
    registry.get(ps.TOPIC_CLASSIFIER)
    spawn.run_all()

    clock.now += 59
    registry.get(ps.TOPIC_CLASSIFIER)
    assert spawn.tasks == []

    # A label moved in the UI: after the TTL the next get starts a refresh and the one after serves it.
    tracer.versions[ps.TOPIC_CLASSIFIER] = served(
        ps.TOPIC_CLASSIFIER, 2, text=SPECS[ps.TOPIC_CLASSIFIER].text + "\nReturn it in UPPERCASE.",
    )
    clock.now += 2
    assert registry.get(ps.TOPIC_CLASSIFIER).version == 1  # stale while the refresh runs
    spawn.run_all()
    current = registry.get(ps.TOPIC_CLASSIFIER)
    assert current.version == 2 and current.text.endswith("UPPERCASE.") and current.matches_repo is False


def test_a_failed_fetch_serves_the_repo_copy_and_waits_before_retrying(caplog: pytest.LogCaptureFixture) -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()  # no versions: every fetch fails
    registry = make_registry(tracer, spawn, clock)
    registry.get(ps.CHAT_ANSWER)
    spawn.run_all()

    assert registry.get(ps.CHAT_ANSWER).source == "repo"
    clock.now += 30
    registry.get(ps.CHAT_ANSWER)
    assert spawn.tasks == []  # inside the 60 s back-off: Langfuse isn't asked again
    clock.now += 31
    registry.get(ps.CHAT_ANSWER)
    assert len(spawn.tasks) == 1


def test_a_failed_refresh_keeps_the_last_good_version() -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    tracer.versions[ps.QUIZ] = served(ps.QUIZ, 4)
    registry = make_registry(tracer, spawn, clock)
    registry.get(ps.QUIZ)
    spawn.run_all()

    tracer.versions[ps.QUIZ] = PROMPT_FETCH_ERROR
    clock.now += 61
    registry.get(ps.QUIZ)
    spawn.run_all()
    assert registry.get(ps.QUIZ).version == 4


def test_a_broken_version_is_rejected_once_and_the_repo_copy_served(caplog: pytest.LogCaptureFixture) -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    tracer.versions[ps.CHAT_ANSWER] = served(ps.CHAT_ANSWER, 1)
    registry = make_registry(tracer, spawn, clock)
    registry.get(ps.CHAT_ANSWER)
    spawn.run_all()
    assert registry.get(ps.CHAT_ANSWER).version == 1

    broken = SPECS[ps.CHAT_ANSWER].text.replace(ps.STRICT_REFUSAL, "Sorry, no idea.")
    tracer.versions[ps.CHAT_ANSWER] = served(ps.CHAT_ANSWER, 2, text=broken)
    for _ in range(2):
        clock.now += 61
        registry.get(ps.CHAT_ANSWER)
        spawn.run_all()

    current = registry.get(ps.CHAT_ANSWER)
    assert current.source == "repo" and current.text == SPECS[ps.CHAT_ANSWER].text  # v1 isn't served either
    rejections = [r for r in caplog.records if "breaks its contract" in r.getMessage()]
    assert len(rejections) == 1
    assert "chat-answer version 2" in rejections[0].getMessage() and "I am not sure" in rejections[0].getMessage()


def test_drift_from_the_repo_copy_is_served_flagged_and_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    config = copy.deepcopy(dict(SPECS[ps.CHAT_ANSWER].config))
    config["closing"] = "Answer now."
    tracer.versions[ps.CHAT_ANSWER] = served(ps.CHAT_ANSWER, 7, config=config)
    registry = make_registry(tracer, spawn, clock)
    registry.get(ps.CHAT_ANSWER)
    spawn.run_all()
    for _ in range(2):
        clock.now += 61
        registry.get(ps.CHAT_ANSWER)
        spawn.run_all()

    current = registry.get(ps.CHAT_ANSWER)
    assert current.source == "langfuse" and current.matches_repo is False
    assert ps.turn_rules(current, "strict", "quick").endswith("\nAnswer now.")
    assert len([r for r in caplog.records if "differs from the repo copy" in r.getMessage()]) == 1


def test_the_noop_tracer_fetches_nothing() -> None:
    assert NOOP_TRACER.fetch_prompt(ps.QUIZ, label="production") == PROMPT_TRACING_OFF


def test_local_prompts_serve_repo_copies() -> None:
    prompt = LOCAL.get(ps.CHAT_ANSWER)
    assert isinstance(prompt, ResolvedPrompt) and prompt.source == "repo" and prompt.version is None
    LOCAL.warm()  # nothing to do, nothing raised


# --- outages are reported once per prompt (owner, checkpoint 3) -----------------------------------
def _warnings(caplog: pytest.LogCaptureFixture, fragment: str) -> List[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and fragment in r.getMessage()]


def test_a_prompt_missing_in_the_project_warns_once_per_prompt_not_every_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    for spec in PROMPT_SPECS:
        tracer.versions[spec.name] = PROMPT_MISSING  # nothing synced to this project yet
    registry = make_registry(tracer, spawn, clock)

    registry.warm()
    spawn.run_all()
    for _ in range(10):  # ten minutes of retries
        clock.now += 61
        for spec in PROMPT_SPECS:
            registry.get(spec.name)
        spawn.run_all()

    missing = _warnings(caplog, "has no version labelled production")
    assert len(missing) == len(PROMPT_SPECS)
    assert all("not synced yet: python -m scripts.sync_prompts --apply" in message for message in missing)
    assert {message.split()[1] for message in missing} == {spec.name for spec in PROMPT_SPECS}
    assert all(registry.get(spec.name).source == "repo" for spec in PROMPT_SPECS)


def test_a_new_outage_after_recovery_is_reported_again(caplog: pytest.LogCaptureFixture) -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    registry = make_registry(tracer, spawn, clock)
    registry.get(ps.QUIZ)
    spawn.run_all()  # no entry: a network error
    tracer.versions[ps.QUIZ] = served(ps.QUIZ, 1)
    clock.now += 61
    registry.get(ps.QUIZ)
    spawn.run_all()
    assert registry.get(ps.QUIZ).version == 1
    tracer.versions[ps.QUIZ] = PROMPT_FETCH_ERROR
    for _ in range(3):
        clock.now += 61
        registry.get(ps.QUIZ)
        spawn.run_all()

    outages = _warnings(caplog, "could not be fetched")
    assert len(outages) == 2
    assert "repo copy" in outages[0] and "last good version" in outages[1]
    assert registry.get(ps.QUIZ).version == 1


def test_a_removed_label_goes_back_to_the_repo_copy() -> None:
    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    tracer.versions[ps.QUIZ] = served(ps.QUIZ, 2)
    registry = make_registry(tracer, spawn, clock)
    registry.get(ps.QUIZ)
    spawn.run_all()
    tracer.versions[ps.QUIZ] = PROMPT_MISSING
    clock.now += 61
    registry.get(ps.QUIZ)
    spawn.run_all()
    assert registry.get(ps.QUIZ).source == "repo"


# --- close() stops the background fetches (owner, checkpoint 3) ------------------------------------
def test_close_waits_for_running_fetches_and_starts_no_more() -> None:
    release = threading.Event()
    started = threading.Event()

    class SlowTracer(FakeTracer):
        def fetch_prompt(self, name: str, *, label: str) -> FetchedPrompt | PromptUnavailable:
            started.set()
            release.wait(timeout=5)
            return super().fetch_prompt(name, label=label)

    tracer = SlowTracer()
    registry = PromptRegistry(tracer, PROMPT_SPECS, label="production", cache_ttl_seconds=60)  # real threads
    registry.warm()
    assert started.wait(timeout=5)
    threads = [t for t in threading.enumerate() if t.name == "prompt-refresh"]
    assert threads

    threading.Timer(0.2, release.set).start()
    registry.close()

    assert not any(t.is_alive() for t in threads)
    calls = len(tracer.calls)
    registry.warm()
    registry.get(ps.QUIZ)
    assert len(tracer.calls) == calls
    assert not any(t.name == "prompt-refresh" and t.is_alive() for t in threading.enumerate())
    assert registry.get(ps.QUIZ).source == "repo"  # still answers, from memory


def test_close_gives_up_on_a_stuck_fetch_after_its_timeout(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    from app.core import prompts as prompts_module

    monkeypatch.setattr(prompts_module, "CLOSE_TIMEOUT_SECONDS", 0.2)
    release = threading.Event()

    class StuckTracer(FakeTracer):
        def fetch_prompt(self, name: str, *, label: str) -> FetchedPrompt | PromptUnavailable:
            release.wait(timeout=5)
            return super().fetch_prompt(name, label=label)

    registry = PromptRegistry(StuckTracer(), [SPECS[ps.QUIZ]], label="production", cache_ttl_seconds=60)
    registry.warm()
    started = time.perf_counter()
    registry.close()
    elapsed = time.perf_counter() - started
    release.set()

    assert elapsed < 1.0
    assert _warnings(caplog, "still running at shutdown")


# --- CO4 with a served prompt (owner, approval 2) --------------------------------------------------
class ServedPrompts:
    """Serves a Langfuse-like chat-answer whose wording differs from the repo copy (a valid version)."""

    def __init__(self) -> None:
        spec = SPECS[ps.CHAT_ANSWER]
        config = copy.deepcopy(dict(spec.config))
        config["modes"]["quick"] = "Answer in three sentences.\n"
        self.prompt = ResolvedPrompt(
            name=ps.CHAT_ANSWER, text=spec.text + "Be encouraging.\n", config=config,
            source="langfuse", version=9, matches_repo=False, link="link-9",
        )
        assert contract_violations(spec, self.prompt.text, self.prompt.config) == []

    def get(self, name: str) -> ResolvedPrompt:
        assert name == ps.CHAT_ANSWER
        return self.prompt

    def warm(self) -> None:
        return None

    def close(self) -> None:
        return None


def test_a_served_chat_prompt_keeps_the_system_instruction_constant() -> None:
    from app.generation.llm_client import LLMClient
    from tests.fakes import FakeGenaiClient

    served_prompts = ServedPrompts()
    client = LLMClient(FakeGenaiClient(), "fake-model", prompts=served_prompts)
    chunks = [{"text": "Backprop computes gradients.", "metadata": {"file_name": "dl.pdf", "page_num": 3}}]
    history: List[Dict[str, str]] = []
    systems = set()
    for turn in range(4):
        for level in ("strict", "loose", "none"):
            for mode in ("quick", "detailed", "step-by-step"):
                payload = client.build_prompt(
                    question=f"question {turn}", context_chunks=chunks, recent_messages=history,
                    grounding_level=level, mode=mode, project_instructions="Use British spelling." if turn % 2 else None,
                )
                systems.add(payload["system_instruction"])
                rules = payload["current_user_text"][payload["current_user_text"].index(ps.TURN_RULES_HEADER):]
                assert f"question {turn}" not in payload["system_instruction"]
                if mode == "quick":
                    assert "Answer in three sentences." in rules  # the served version's per-turn text
        history += [{"role": "user", "content": f"question {turn}"}, {"role": "assistant", "content": "answer"}]

    assert systems == {served_prompts.prompt.text}  # one string: every turn, level, mode, history length


# --- a check that raises is a rejection, never a dead refresh thread (owner, checkpoint 3 fix) -----
def test_accept_version_raises_prompt_contract_error_with_the_problems() -> None:
    from app.core.prompts import PromptContractError, accept_version

    broken = served(ps.QUIZ_PROJECT_RULES, 5, text=SPECS[ps.QUIZ_PROJECT_RULES].text.replace(ps.NOT_COVERED, "NONE"))
    with pytest.raises(PromptContractError) as raised:
        accept_version(SPECS[ps.QUIZ_PROJECT_RULES], broken)
    assert raised.value.problems == ["missing text 'NOT_COVERED'"]


def test_a_check_that_raises_rejects_the_version_and_the_next_refresh_still_runs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    from app.core import prompts as prompts_module

    real_check = prompts_module.contract_violations

    def exploding_check(spec: Any, text: Any, config: Any) -> List[str]:
        raise TypeError("config value of an unexpected type")

    tracer, spawn, clock = FakeTracer(), Deferred(), Clock()
    tracer.versions[ps.CHAT_ANSWER] = served(ps.CHAT_ANSWER, 3)
    registry = make_registry(tracer, spawn, clock)
    monkeypatch.setattr(prompts_module, "contract_violations", exploding_check)

    registry.get(ps.CHAT_ANSWER)
    spawn.run_all()  # would raise here if the exception escaped the refresh

    assert registry.get(ps.CHAT_ANSWER).source == "repo"
    (rejection,) = _warnings(caplog, "breaks its contract")
    assert "chat-answer version 3" in rejection and "unreadable version (TypeError)" in rejection
    assert "Traceback" not in caplog.text

    monkeypatch.setattr(prompts_module, "contract_violations", real_check)
    tracer.versions[ps.CHAT_ANSWER] = served(ps.CHAT_ANSWER, 4)
    clock.now += 61
    registry.get(ps.CHAT_ANSWER)
    assert len(spawn.tasks) == 1  # the refresh was rescheduled after the rejection
    spawn.run_all()
    current = registry.get(ps.CHAT_ANSWER)
    assert current.source == "langfuse" and current.version == 4


def test_a_check_that_raises_on_a_real_thread_leaves_no_thread_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import prompts as prompts_module

    def exploding_check(spec: Any, text: Any, config: Any) -> List[str]:
        raise KeyError("grounding")

    escaped: List[BaseException] = []
    monkeypatch.setattr(threading, "excepthook", lambda args: escaped.append(args.exc_value))
    monkeypatch.setattr(prompts_module, "contract_violations", exploding_check)
    tracer = FakeTracer()
    tracer.versions[ps.QUIZ] = served(ps.QUIZ, 2)
    registry = PromptRegistry(tracer, [SPECS[ps.QUIZ]], label="production", cache_ttl_seconds=60)  # real threads

    registry.warm()
    registry.close()  # waits for the fetch

    assert escaped == []
    assert registry.get(ps.QUIZ).source == "repo"


def test_a_missing_experiment_label_points_to_the_ui_not_the_sync(caplog: pytest.LogCaptureFixture) -> None:
    # Owner, Day 25 step 3: the sync script only ever sets production, so it can't fix another label.
    tracer, spawn = FakeTracer(), Deferred()
    tracer.versions[ps.QUIZ] = PROMPT_MISSING
    registry = PromptRegistry(
        tracer, [SPECS[ps.QUIZ]], label="experiment", cache_ttl_seconds=60, spawn=spawn, clock=Clock(),
    )
    registry.warm()
    spawn.run_all()

    (message,) = _warnings(caplog, "has no version labelled experiment")
    assert "add the label to a version in the Langfuse UI, or unset LANGFUSE_PROMPT_LABEL" in message
    assert "sync_prompts" not in message
