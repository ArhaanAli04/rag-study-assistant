"""Day 24: token usage read from Gemini responses, without ever changing what the user receives.

Streams carry usage on the final chunk only; a stream that fails or is closed early leaves it unknown
(None), never zeros. Reading goes through tracing.guarded: a response of an unexpected shape costs its
usage, never the answer.
"""
import logging
from typing import Any, Dict, Iterator, List

import pytest

from app.core import tracing
from app.core.tracing import TokenUsage, UsageSink, read_usage
from app.generation.concept_extractor import ConceptExtractor
from app.generation.llm_client import LLMClient
from app.generation.topic_classifier import TopicClassifier
from tests.fakes import FakeGemini, FakeGenaiClient, FakeUsageMetadata

PAYLOAD: Dict[str, Any] = {"system_instruction": "Be helpful.", "contents": [], "current_user_text": "What is an RNN?"}


@pytest.fixture(autouse=True)
def fresh_warnings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tracing, "_warned_operations", set())
    monkeypatch.setattr(logging.getLogger("rag_assistant"), "propagate", True)


def client() -> LLMClient:
    return LLMClient(FakeGenaiClient(), "fake-model")


# --- TokenUsage --------------------------------------------------------------------------------------

def test_langfuse_buckets_are_exclusive_so_cached_tokens_are_not_counted_twice() -> None:
    usage = TokenUsage(prompt=1000, cached=600, candidates=200, thoughts=50)

    assert usage.as_langfuse_usage() == {
        "input": 400, "input_cached_tokens": 600, "output": 200, "output_reasoning_tokens": 50,
    }
    # Langfuse derives total as the sum of the buckets: exactly Gemini's prompt + output + thinking.
    assert sum(usage.as_langfuse_usage().values()) == 1000 + 200 + 50


def test_read_usage_maps_geminis_fields_and_treats_missing_counts_as_zero() -> None:
    response = FakeUsageMetadata(prompt_token_count=120, candidates_token_count=30)

    assert read_usage(type("R", (), {"usage_metadata": response})()) == TokenUsage(120, 0, 30, 0)


@pytest.mark.parametrize("response", [None, object(), type("R", (), {"usage_metadata": None})()])
def test_no_usage_is_unknown_not_zero(response: Any) -> None:
    assert read_usage(response) is None


def test_a_malformed_usage_is_swallowed_and_warned_once(caplog: pytest.LogCaptureFixture) -> None:
    broken = type("R", (), {"usage_metadata": FakeUsageMetadata(prompt_token_count="many", candidates_token_count=1)})()

    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        assert read_usage(broken) is None
        assert read_usage(broken) is None

    warnings = [r for r in caplog.records if "reading token usage" in r.getMessage()]
    assert len(warnings) == 1 and "many" not in caplog.text


# --- streaming: the chat answer -------------------------------------------------------------------

def test_a_stream_reports_the_final_chunks_usage_and_yields_the_same_tokens(gemini: FakeGemini) -> None:
    gemini.streams.append(["An RNN ", "keeps a hidden state."])
    gemini.streams.append(["An RNN ", "keeps a hidden state."])
    gemini.cached_tokens = 2
    sink = UsageSink()

    with_sink = list(client().stream_answer(PAYLOAD, usage=sink))
    without_sink = list(client().stream_answer(PAYLOAD))

    assert with_sink == without_sink == ["An RNN ", "keeps a hidden state."]
    assert sink.usage is not None and sink.usage.cached == 2 and sink.usage.candidates > 0


def test_a_stream_without_usage_leaves_it_unknown(gemini: FakeGemini) -> None:
    gemini.send_usage = False
    sink = UsageSink()

    tokens = list(client().stream_answer(PAYLOAD, usage=sink))

    assert tokens == gemini.default_stream
    assert sink.usage is None


def test_a_stream_closed_early_leaves_the_usage_unknown(gemini: FakeGemini) -> None:
    """The user disconnected: Starlette closes the generator before the final chunk is read."""
    gemini.streams.append(["one ", "two ", "three"])
    sink = UsageSink()

    stream = client().stream_answer(PAYLOAD, usage=sink)
    assert next(stream) == "one "
    stream.close()

    assert sink.usage is None


def test_a_stream_that_fails_leaves_the_usage_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = client()

    def failing_stream(**_: Any) -> Iterator[Any]:
        yield type("Chunk", (), {"text": "partial ", "usage_metadata": None})()
        raise ConnectionError("dropped")

    monkeypatch.setattr(llm.client.models, "generate_content_stream", failing_stream)
    sink = UsageSink()

    received: List[str] = []
    with pytest.raises(RuntimeError, match="Streaming LLM call failed"):
        for token in llm.stream_answer(PAYLOAD, usage=sink):
            received.append(token)

    assert received == ["partial "]
    assert sink.usage is None


def test_a_malformed_final_chunk_costs_the_usage_not_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = client()
    bad_usage = FakeUsageMetadata(prompt_token_count=object(), candidates_token_count=1)  # type: ignore[arg-type]

    def stream(**_: Any) -> Iterator[Any]:
        yield type("Chunk", (), {"text": "Fine ", "usage_metadata": None})()
        yield type("Chunk", (), {"text": "answer.", "usage_metadata": bad_usage})()

    monkeypatch.setattr(llm.client.models, "generate_content_stream", stream)
    sink = UsageSink()

    assert list(llm.stream_answer(PAYLOAD, usage=sink)) == ["Fine ", "answer."]
    assert sink.usage is None


# --- non-streaming: quiz, topic tagging, concept extraction ------------------------------------------

def test_generate_answer_reports_usage_and_logs_counts_only(
    gemini: FakeGemini, caplog: pytest.LogCaptureFixture
) -> None:
    gemini.replies.append("Q1. What is an RNN?")
    sink = UsageSink()

    with caplog.at_level(logging.INFO, logger="rag_assistant.usage"):
        text = client().generate_answer(PAYLOAD, usage=sink, call="quiz")

    assert text == "Q1. What is an RNN?"
    assert sink.usage is not None and sink.usage.prompt > 0
    line = next(r.getMessage() for r in caplog.records if r.name == "rag_assistant.usage")
    assert line.startswith("Gemini usage quiz (fake-model): prompt ")
    assert "RNN" not in line  # counts only, never content


class _RaisingLogger:
    def info(self, *_: Any, **__: Any) -> None:
        raise RuntimeError("usage bookkeeping broke")


def test_a_raising_record_usage_never_retries_or_trips_the_breaker(
    gemini: FakeGemini, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """record_usage fails inside (its log call raises) right after a successful Gemini call: exactly
    one generate_content call, the answer is returned, and the circuit breaker doesn't move."""
    monkeypatch.setattr(tracing, "usage_logger", _RaisingLogger())
    gemini.replies.append("The answer.")
    llm = client()

    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        assert llm.generate_answer(PAYLOAD) == "The answer."

    assert len(gemini.prompts) == 1  # exactly one generate_content call: no retry
    assert llm._consecutive_failures == 0 and llm._circuit_open is False
    assert "recording token usage failed (RuntimeError)" in caplog.text


def test_a_raising_record_usage_leaves_a_stream_untouched(
    gemini: FakeGemini, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tracing, "usage_logger", _RaisingLogger())
    llm = client()

    assert list(llm.stream_answer(PAYLOAD, usage=UsageSink())) == gemini.default_stream
    assert llm._consecutive_failures == 0 and llm._circuit_open is False


def test_a_successful_call_with_broken_usage_still_returns_the_answer(gemini: FakeGemini) -> None:
    """The real record_usage never raises on a bad response: read_usage is guarded."""
    gemini.replies.append("The answer.")
    llm = client()
    bad = FakeUsageMetadata(prompt_token_count="lots", candidates_token_count=1)  # type: ignore[arg-type]
    original = llm.client.models.generate_content

    def with_bad_usage(**kwargs: Any) -> Any:
        response = original(**kwargs)
        response.usage_metadata = bad
        return response

    llm.client.models.generate_content = with_bad_usage  # type: ignore[method-assign]
    sink = UsageSink()

    assert llm.generate_answer(PAYLOAD, usage=sink) == "The answer."
    assert len(gemini.prompts) == 1 and sink.usage is None
    assert llm._consecutive_failures == 0 and llm._circuit_open is False


def test_the_topic_classifier_reports_usage(gemini: FakeGemini) -> None:
    gemini.replies.append("Deep Learning")
    sink = UsageSink()

    result = TopicClassifier(FakeGenaiClient(), "fake-model").classify_topic("What is an RNN?", usage=sink)

    assert result["topic"] == "Deep Learning"
    assert sink.usage is not None and sink.usage.candidates > 0


def test_concept_extraction_reports_usage_and_none_when_no_call_is_made(gemini: FakeGemini) -> None:
    long_passage = "Recurrent neural networks keep a hidden state across time steps. " * 4
    retrieval = {
        "document_results": [{"text": long_passage, "metadata": {"file_name": "rnn.pdf", "page_num": 3}}],
        "web_results": [], "sources": {"document_sources": ["rnn.pdf"], "web_sources": []},
    }
    gemini.replies.append('{"nodes": [], "edges": []}')
    called, skipped = UsageSink(), UsageSink()
    extractor = ConceptExtractor(FakeGenaiClient(), "fake-model")

    extractor.extract_concepts_from_hybrid_sources("RNNs", retrieval, usage=called)
    extractor.extract_concepts_from_hybrid_sources(
        "RNNs", {"document_results": [], "web_results": [], "sources": {}}, usage=skipped,
    )

    assert called.usage is not None and called.usage.prompt > 0
    assert skipped.usage is None  # too little context: no Gemini call, so nothing to count
