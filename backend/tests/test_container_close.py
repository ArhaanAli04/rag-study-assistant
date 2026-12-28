"""Day 25: Services.close stops the prompt refreshes before the tracer shuts down, because a fetch still
running uses the tracer's Langfuse client."""
from dataclasses import fields
from typing import Any, List

import pytest

from app.core.config import Settings, settings
from app.core.prompts import LocalPrompts, PromptRegistry
from app.core.tracing import NOOP_TRACER
from app.generation.passage_reranker import GeminiPassageReranker
from app.generation.prompt_specs import PASSAGE_RERANKER, PROMPT_SPECS
from app.services import container
from app.services.container import Services, build_prompts, build_services


class Recorder:
    def __init__(self, name: str, calls: List[str]) -> None:
        self._name = name
        self._calls = calls

    def close(self) -> None:
        self._calls.append(f"{self._name}.close")

    def shutdown(self) -> None:
        self._calls.append(f"{self._name}.shutdown")


def test_close_stops_prompt_fetches_before_the_tracer_shuts_down() -> None:
    calls: List[str] = []
    stubs: dict[str, Any] = {f.name: Recorder(f.name, calls) for f in fields(Services)}
    Services(**stubs).close()

    assert calls.index("prompts.close") < calls.index("tracer.shutdown")


@pytest.mark.parametrize("enabled", [False, True])
def test_the_reranker_exists_only_when_the_setting_is_on(enabled: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings.model_fields["RERANK_ENABLED"].default is False
    monkeypatch.setattr(settings, "RERANK_ENABLED", enabled)
    services = build_services()
    try:
        reranker = services.retrieval_service.reranker
        if not enabled:
            assert reranker is None
            return
        assert isinstance(reranker, GeminiPassageReranker)
        assert reranker.client is services.gemini_client and reranker.prompts is services.prompts
        assert reranker.model_name == settings.GEMINI_GENERATION_MODEL
    finally:
        services.close()


def test_tracing_off_means_repo_copies_only() -> None:
    assert isinstance(build_prompts(NOOP_TRACER), LocalPrompts)


def test_tracing_on_means_the_registry() -> None:
    class EnabledTracer:
        enabled = True

    prompts = build_prompts(EnabledTracer())  # type: ignore[arg-type]
    assert isinstance(prompts, PromptRegistry)
    prompts.close()


@pytest.mark.parametrize("enabled", [False, True])
def test_the_reranker_prompt_is_fetched_only_when_the_setting_is_on(enabled: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    fetched: List[str] = []

    class RecordingRegistry(PromptRegistry):
        def _refresh_if_due(self, name: str) -> None:
            fetched.append(name)

    class EnabledTracer:
        enabled = True

    monkeypatch.setattr(settings, "RERANK_ENABLED", enabled)
    monkeypatch.setattr(container, "PromptRegistry", RecordingRegistry)
    prompts = build_prompts(EnabledTracer())  # type: ignore[arg-type]
    prompts.warm()
    prompts.close()

    others = {spec.name for spec in PROMPT_SPECS} - {PASSAGE_RERANKER}
    assert set(fetched) == (others | {PASSAGE_RERANKER} if enabled else others)


def test_the_container_hands_one_prompt_source_to_every_prompt_user() -> None:
    services = container.build_services()
    try:
        assert services.llm_client.prompts is services.prompts
        assert services.chat_pipeline.llm_client.prompts is services.prompts
        assert services.chat_pipeline.topic_classifier.prompts is services.prompts
        assert services.concept_map_service.extractor.prompts is services.prompts
    finally:
        services.close()
