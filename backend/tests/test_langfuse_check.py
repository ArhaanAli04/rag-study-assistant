"""Day 23: scripts/langfuse_check.py prints only what may be pasted (owner's checkpoint 3 note 3):
"auth ok" or a failure class, the environment / content switches, and span names + types + ms. Never
a key, the host, a span's input / output / metadata, or an error's message."""
import datetime as dt
import logging
from types import SimpleNamespace
from typing import Any, Iterator, List

import httpx
import pytest
from langfuse.api.commons.errors.unauthorized_error import UnauthorizedError
from pydantic import SecretStr

from app.core.config import settings
from scripts import langfuse_check

PUBLIC = "pk-lf-" + "PUBLICKEY1234"
SECRET = "sk-lf-" + "SECRETKEY5678"
HOST = "https://cloud.langfuse.com"
T0 = dt.datetime(2026, 12, 12, 10, 0, 0, tzinfo=dt.timezone.utc)

CONFIG = settings.model_copy(update={
    "LANGFUSE_PUBLIC_KEY": PUBLIC, "LANGFUSE_SECRET_KEY": SecretStr(SECRET), "LANGFUSE_HOST": HOST,
    "LANGFUSE_ENVIRONMENT": "development", "LANGFUSE_CAPTURE_CONTENT": True,
})


def observation(oid: str, name: str, kind: str, start_ms: int, end_ms: int, parent: str | None = None) -> Any:
    # input / output / metadata set as if the API had returned them anyway: none may be printed.
    return SimpleNamespace(
        id=oid, trace_id="trace-1", name=name, type=kind, parent_observation_id=parent,
        start_time=T0 + dt.timedelta(milliseconds=start_ms), end_time=T0 + dt.timedelta(milliseconds=end_ms),
        input="SECRET-INPUT question", output="SECRET-OUTPUT answer", metadata={"note": "SECRET-METADATA"},
    )


TRACE = [
    observation("r", "chat", "CHAIN", 0, 4200),
    observation("g", "guardrail", "GUARDRAIL", 1, 2, parent="r"),
    observation("q", "retrieve", "RETRIEVER", 10, 900, parent="r"),
    observation("v", "vector_search", "RETRIEVER", 20, 80, parent="q"),
    observation("gen", "generation", "GENERATION", 1000, 4100, parent="r"),
]


class FakeApi:
    def __init__(self, projects: Any = None, error: Exception | None = None) -> None:
        self.calls: List[dict] = []
        self._projects = projects if projects is not None else SimpleNamespace(data=[object()])
        self._error = error
        self.projects = SimpleNamespace(get=self._get_projects)
        self.observations = SimpleNamespace(get_many=self._get_many)

    def _get_projects(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._projects

    def _get_many(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        data = [TRACE[0]] if kwargs.get("is_root_observation") else TRACE
        return SimpleNamespace(data=data, meta=SimpleNamespace(cursor=None))


class FakeClient:
    def __init__(self, api: FakeApi) -> None:
        self.api = api
        self.shut_down = False

    def shutdown(self) -> None:
        self.shut_down = True


@pytest.fixture(autouse=True)
def restore_log_levels() -> Iterator[None]:
    """main() quiets httpx / httpcore / langfuse for the process; put them back after each test."""
    names = ("httpx", "httpcore", "langfuse")
    saved = {n: logging.getLogger(n).level for n in names}
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


def run(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, api: FakeApi, *argv: str) -> tuple[int, str, FakeClient]:
    client = FakeClient(api)
    monkeypatch.setattr(langfuse_check, "build_client", lambda _config: client)
    with caplog.at_level(logging.INFO, logger="langfuse_check"):
        code = langfuse_check.main(list(argv), config=CONFIG)
    return code, caplog.text, client


def assert_nothing_secret(output: str) -> None:
    for forbidden in (PUBLIC, SECRET, "PUBLICKEY", "SECRETKEY", HOST, "cloud.langfuse.com", "SECRET-"):
        assert forbidden not in output


def test_auth_ok_is_one_line_with_the_switches_only(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    code, output, client = run(monkeypatch, caplog, FakeApi())

    assert code == 0 and client.shut_down
    assert output.strip().splitlines()[-1].endswith("Langfuse auth: ok (environment development, content on)")
    assert_nothing_secret(output)


def test_a_rejected_key_prints_the_class_not_the_message(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    error = UnauthorizedError(body={"message": f"Invalid credentials for {PUBLIC} at {HOST}"})
    code, output, _ = run(monkeypatch, caplog, FakeApi(error=error))

    assert code == 1
    assert "Langfuse auth: failed (UnauthorizedError; environment development, content on)" in output
    assert_nothing_secret(output)


def test_a_network_error_prints_the_class_not_the_url(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    error = httpx.ConnectError(f"cannot reach {HOST}/api/public/projects")
    code, output, _ = run(monkeypatch, caplog, FakeApi(error=error))

    assert code == 1 and "Langfuse auth: failed (ConnectError;" in output
    assert_nothing_secret(output)


def test_keys_matching_no_project_fail(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    code, output, _ = run(monkeypatch, caplog, FakeApi(projects=SimpleNamespace(data=[])))
    assert code == 1 and "no project for these keys" in output


def test_no_keys_builds_nothing(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def must_not_build(_config: Any) -> None:
        raise AssertionError("no client without keys")

    monkeypatch.setattr(langfuse_check, "build_client", must_not_build)
    with caplog.at_level(logging.INFO, logger="langfuse_check"):
        code = langfuse_check.main([], config=settings)  # conftest keeps the keys empty
    assert code == 1 and "no keys set" in caplog.text


def test_siblings_starting_in_the_same_millisecond_print_in_the_order_they_ran() -> None:
    # The live Day 23 trace printed decomposition after retrieve and l1_cache after embed_query: each 0 ms
    # span shares its start millisecond with the next sibling, and the API listed the longer one first.
    spans = [
        observation("r", "chat", "CHAIN", 0, 3000),
        observation("q", "retrieve", "RETRIEVER", 5, 600, parent="r"),
        observation("e", "embed_query", "EMBEDDING", 5, 500, parent="q"),
        observation("l", "l1_cache", "SPAN", 5, 5, parent="q"),
        observation("d", "decomposition", "SPAN", 5, 5, parent="r"),
        observation("o", "open_child", "SPAN", 5, 5, parent="q"),
    ]
    spans[-1].end_time = None  # still open: after its finished siblings with the same start

    assert langfuse_check.tree_lines(spans) == [
        "chat (chain) 3000 ms",
        "  decomposition (span) 0 ms",
        "  retrieve (retriever) 595 ms",
        "    l1_cache (span) 0 ms",
        "    embed_query (embedding) 495 ms",
        "    open_child (span) open",
    ]


def test_last_trace_prints_names_types_and_ms_and_never_asks_for_io(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    api = FakeApi()
    code, output, _ = run(monkeypatch, caplog, api, "--last-trace")

    assert code == 0
    lines = output.splitlines()
    assert any("Newest trace: chat, 5 spans" in line for line in lines)
    assert any(line.endswith("UTC, trace id trace-1") for line in lines)  # matches the JSON logs' trace_id
    assert "chat (chain) 4200 ms" in output
    assert "  guardrail (guardrail) 1 ms" in output
    assert "  retrieve (retriever) 890 ms" in output
    assert "    vector_search (retriever) 60 ms" in output  # nested under retrieve
    assert "  generation (generation) 3100 ms" in output
    assert_nothing_secret(output)
    # Input, output and metadata are never even requested from the API (usage = counts and cost only).
    assert api.calls and all(call["fields"] == "core,basic,usage,prompt" for call in api.calls)


def test_a_generation_shows_its_usage_buckets_and_cost() -> None:
    # Day 24: the live check reads cached tokens turn by turn from here.
    generation = observation("gen", "generation", "GENERATION", 0, 3000)
    generation.usage_details = {"input": 412, "input_cached_tokens": 4096, "output": 380, "output_reasoning_tokens": 0}
    generation.total_cost = 0.000412
    unknown = observation("t", "topic_tagging", "GENERATION", 0, 200)
    unknown.usage_details = {}  # usage never arrived ("unknown"): nothing printed, not zeros

    lines = langfuse_check.tree_lines([generation, unknown])

    assert "generation (generation) 3000 ms | input 412, cached 4096, output 380, thinking 0, cost $0.000412" in lines
    assert "topic_tagging (generation) 200 ms" in lines


def test_usage_without_a_model_price_says_cost_n_a() -> None:
    generation = observation("gen", "generation", "GENERATION", 0, 100)
    generation.usage_details = {"input": 10, "output": 5}
    generation.total_cost = None  # no model definition in the project yet

    assert langfuse_check.tree_lines([generation]) == [
        "generation (generation) 100 ms | input 10, cached 0, output 5, thinking 0, cost n/a",
    ]


def test_a_generation_shows_the_prompt_version_it_linked() -> None:
    # Day 25: the relabel check reads "prompt topic-classifier v2" from here.
    linked = observation("t", "topic_tagging", "GENERATION", 0, 200)
    linked.prompt_name, linked.prompt_version = "topic-classifier", 2
    repo_copy = observation("gen", "generation", "GENERATION", 300, 900)  # repo copy: never linked

    lines = langfuse_check.tree_lines([linked, repo_copy])

    assert lines == ["topic_tagging (generation) 200 ms | prompt topic-classifier v2", "generation (generation) 600 ms"]
