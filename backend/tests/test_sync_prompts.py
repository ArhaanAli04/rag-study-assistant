"""Day 25: scripts/sync_prompts.py pushes committed repo copies as `production`, and only those."""
import logging
import subprocess
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional, Tuple

import httpx
import pytest
from langfuse.api import NotFoundError
from pydantic import SecretStr

from app.core.config import settings
from app.generation import prompt_specs as ps
from app.generation.prompt_specs import PROMPT_SPECS
from scripts import sync_prompts

SPECS = {spec.name: spec for spec in PROMPT_SPECS}
KEYED = settings.model_copy(update={
    "LANGFUSE_PUBLIC_KEY": "pk-lf-test-sync", "LANGFUSE_SECRET_KEY": SecretStr("sk-lf-test-sync"),
})


class FakeLangfuse:
    """``production`` maps a prompt name to (text, config, version); a name without one 404s."""

    def __init__(self, production: Optional[Dict[str, Tuple[str, Dict[str, Any], int]]] = None) -> None:
        self.production = production or {}
        self.created: List[Dict[str, Any]] = []
        self.fetch_labels: List[str] = []
        self.api = SimpleNamespace(projects=SimpleNamespace(get=lambda: SimpleNamespace(data=[SimpleNamespace(name="rag-dev")])))

    def get_prompt(self, name: str, **kwargs: Any) -> Any:
        self.fetch_labels.append(kwargs["label"])
        if name not in self.production:
            raise NotFoundError(body={"message": "Prompt not found"})
        text, config, version = self.production[name]
        return SimpleNamespace(prompt=text, config=config, version=version)

    def create_prompt(self, **kwargs: Any) -> Any:
        self.created.append(kwargs)
        current = self.production.get(kwargs["name"], (None, None, 0))[2]
        return SimpleNamespace(version=current + 1)

    def shutdown(self) -> None:
        return None


@pytest.fixture(autouse=True)
def restore_log_levels() -> Iterator[None]:
    """main() quiets httpx / httpcore / langfuse for the process; put them back after each test."""
    names = ("httpx", "httpcore", "langfuse")
    saved = {n: logging.getLogger(n).level for n in names}
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


def run(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, client: FakeLangfuse, *argv: str,
    commit: str = "abc1234",
) -> Tuple[int, str]:
    monkeypatch.setattr(sync_prompts, "build_client", lambda _config: client)
    monkeypatch.setattr(sync_prompts, "git_commit", lambda: commit)
    caplog.set_level(logging.INFO, logger="sync_prompts")
    code = sync_prompts.main(list(argv), config=KEYED)
    return code, "\n".join(r.getMessage() for r in caplog.records if r.name == "sync_prompts")


def repo_copy(name: str, version: int) -> Tuple[str, Dict[str, Any], int]:
    return SPECS[name].text, dict(SPECS[name].config), version


def test_a_dry_run_reports_each_prompt_and_creates_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeLangfuse({
        ps.CHAT_ANSWER: repo_copy(ps.CHAT_ANSWER, 1),
        ps.QUIZ: (SPECS[ps.QUIZ].text + "\nBe kind.", dict(SPECS[ps.QUIZ].config), 2),
    })
    code, output = run(monkeypatch, caplog, client)

    assert code == 0 and client.created == []
    assert "Langfuse project rag-dev (environment development), label production" in output
    assert "chat-answer: unchanged (production v1 is the repo copy)" in output
    assert "quiz: differs from production v2" in output
    assert "topic-classifier: missing (no production version)" in output
    assert f"Dry run: {len(PROMPT_SPECS) - 1} to push, 1 unchanged. Run with --apply to push them." in output
    assert set(client.fetch_labels) == {"production"}


def test_apply_pushes_what_changed_labelled_production_with_the_commit(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeLangfuse({ps.CHAT_ANSWER: repo_copy(ps.CHAT_ANSWER, 1)})
    code, output = run(monkeypatch, caplog, client, "--apply")

    assert code == 0
    assert sorted(c["name"] for c in client.created) == sorted(n for n in SPECS if n != ps.CHAT_ANSWER)
    for created in client.created:
        spec = SPECS[created["name"]]
        assert created["prompt"] == spec.text and created["config"] == dict(spec.config)
        assert created["labels"] == ["production"] and created["type"] == "text"
        assert created["commit_message"] == "scripts.sync_prompts from commit abc1234"
    assert "repo commit abc1234" in output
    assert "topic-classifier: missing (no production version) -> created v1, labelled production, from commit abc1234" in output
    assert "chat-answer: unchanged" in output


def test_the_output_never_contains_prompt_text_or_keys(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    _, output = run(monkeypatch, caplog, FakeLangfuse(), "--apply")
    assert ps.STRICT_REFUSAL not in output and "expert quiz creator" not in output
    assert "pk-lf-test-sync" not in output and "sk-lf-test-sync" not in output


def test_uncommitted_prompt_changes_refuse_apply(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    def fake_git(args: List[str], **kwargs: Any) -> Any:
        dirty = " M backend/app/generation/prompt_specs.py" if args[1] == "status" else "abc1234"
        return subprocess.CompletedProcess(args, 0, stdout=dirty, stderr="")

    client = FakeLangfuse()
    monkeypatch.setattr(sync_prompts, "build_client", lambda _config: client)
    monkeypatch.setattr(sync_prompts.subprocess, "run", fake_git)
    caplog.set_level(logging.INFO, logger="sync_prompts")

    assert sync_prompts.main(["--apply"], config=KEYED) == 1
    assert client.created == []
    assert "Refused: app/generation/prompt_specs.py has uncommitted changes" in caplog.text


def test_a_committed_tree_gives_the_short_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_git(args: List[str], **kwargs: Any) -> Any:
        return subprocess.CompletedProcess(args, 0, stdout="" if args[1] == "status" else "17ef46e\n", stderr="")

    monkeypatch.setattr(sync_prompts.subprocess, "run", fake_git)
    assert sync_prompts.git_commit() == "17ef46e"


def test_a_repo_copy_that_breaks_its_contract_is_never_pushed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(sync_prompts, "contract_violations", lambda spec, text, config: ["missing text 'NOT_COVERED'"])
    client = FakeLangfuse()
    code, output = run(monkeypatch, caplog, client, "--apply")
    assert code == 1 and client.created == []
    assert "breaks its own contract" in output


def test_a_langfuse_error_prints_the_class_only(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    class Failing(FakeLangfuse):
        def get_prompt(self, name: str, **kwargs: Any) -> Any:
            raise httpx.ConnectError("https://cloud.langfuse.com/api/public/v2/prompts refused")

    code, output = run(monkeypatch, caplog, Failing())
    assert code == 1
    assert "Langfuse request failed (ConnectError)" in output and "cloud.langfuse.com" not in output


def test_no_keys_syncs_nothing(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(sync_prompts, "build_client", lambda _config: pytest.fail("no client without keys"))
    caplog.set_level(logging.INFO, logger="sync_prompts")
    assert sync_prompts.main([], config=settings) == 1  # the suite has no Langfuse keys
    assert "no keys set" in caplog.text
