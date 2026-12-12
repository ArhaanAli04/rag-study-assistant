"""backend/scripts/smoke.py (Day 22): the post-deploy smoke, against a fake API on httpx.MockTransport.

The fake keeps documents and sessions like the real API, reads the codeword back out of the uploaded
PDF, and can be told to break one step. What matters: every failure names its step, the smoke's own
document and chat are deleted even after a failure, leftovers of a crashed run are cleaned first, and
neither the password nor the token ever reaches the output.
"""
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import pytest

from app.ingestion.parsers.pdf import extract_pdf_text
from scripts import smoke
from scripts.smoke import SMOKE_FILE_NAME, SmokeFailure, run_full, smoke_document, wait_for_health

COMMIT = "8fc0eaf" + "1" * 33
TOKEN = "eyJ-fake-smoke-token"
PASSWORD = "smoke-password-xyz"
CODEWORD = re.compile(rb"KESTREL-[0-9A-F]{6}")


class FakeApi:
    def __init__(self) -> None:
        self.commit = COMMIT
        self.tracing: Optional[str] = "on"  # None = a release older than Day 24, without the field
        self.documents: Dict[int, str] = {}
        self.sessions: Dict[int, str] = {}
        self.codeword = ""
        self.next_id = 100
        self.upload_status = 200
        self.answer_with_codeword = True
        self.cite_the_pdf = True
        self.error_frame = False
        self.end_with_done = True
        self.requests: List[str] = []

    def new_id(self) -> int:
        self.next_id += 1
        return self.next_id

    def sse(self, frames: List[Any]) -> bytes:
        lines = [f"data: {json.dumps(frame)}\n\n" for frame in frames]
        if self.end_with_done:
            lines.append("data: [DONE]\n\n")
        return "".join(lines).encode()

    def handle(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.requests.append(f"{method} {path}")
        if path == "/health":
            body = {"status": "ok", "commit": self.commit}
            if self.tracing is not None:
                body["tracing"] = self.tracing
            return httpx.Response(200, json=body)
        if path == "/login":
            ok = f"password={PASSWORD}" in request.content.decode()
            return httpx.Response(200, json={"access_token": TOKEN}) if ok else httpx.Response(401)
        if path != "/chat/stream" and request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401)
        if path == "/documents" and method == "GET":
            return httpx.Response(200, json=[{"id": i, "filename": n} for i, n in self.documents.items()])
        if path.startswith("/documents/") and method == "DELETE":
            return httpx.Response(200 if self.documents.pop(int(path.rsplit("/", 1)[1]), None) else 404)
        if path == "/sessions" and method == "GET":
            return httpx.Response(200, json=[{"id": i, "title": t} for i, t in self.sessions.items()])
        if path.startswith("/sessions/") and method == "DELETE":
            return httpx.Response(200 if self.sessions.pop(int(path.rsplit("/", 1)[1]), None) else 404)
        if path == "/upload":
            found = CODEWORD.search(request.content)
            self.codeword = found.group().decode() if found else ""
            doc_id = self.new_id()
            self.documents[doc_id] = SMOKE_FILE_NAME  # the row exists even when indexing fails (502)
            if self.upload_status != 200:
                return httpx.Response(self.upload_status, json={"detail": "storage down"})
            return httpx.Response(200, json={"document_id": doc_id, "status": "new", "chunks_indexed": 1})
        if path == "/chat/stream":
            assert request.url.params["token"] == TOKEN
            session_id = self.new_id()
            self.sessions[session_id] = request.url.params["query"][:60] + "..."
            source = {"file_name": SMOKE_FILE_NAME if self.cite_the_pdf else "other.pdf", "page_num": 1}
            frames: List[Any] = [{"type": "metadata", "data": {"session_id": session_id, "sources": [source]}}]
            if self.error_frame:
                frames.append({"type": "error", "data": "The AI service is unavailable."})
            else:
                answer = f"The codeword is {self.codeword}." if self.answer_with_codeword else "I don't know."
                frames += [{"type": "token", "data": part} for part in answer.split(" ")]
                frames.append({"type": "message_id", "data": 7})
            return httpx.Response(200, content=self.sse(frames), headers={"content-type": "text/event-stream"})
        return httpx.Response(404)


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
def client(api: FakeApi) -> httpx.Client:
    return httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(api.handle))


@pytest.fixture(autouse=True)
def no_poll_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke, "HEALTH_POLL_SECONDS", 0.0)


def run(client: httpx.Client) -> Optional[SmokeFailure]:
    try:
        run_full(client, "smoke@example.test", PASSWORD, COMMIT, wait=0)
    except SmokeFailure as failure:
        return failure
    return None


def test_the_generated_pdf_is_read_back_by_the_apps_own_parser(tmp_path: Path) -> None:
    path = tmp_path / SMOKE_FILE_NAME
    path.write_bytes(smoke_document("KESTREL-ABC123"))

    pages = extract_pdf_text(str(path))

    assert len(pages) == 1
    assert "KESTREL-ABC123" in pages[0]["text"]


def test_a_healthy_deploy_passes_and_leaves_nothing_behind(api: FakeApi, client: httpx.Client) -> None:
    assert run(client) is None

    assert api.documents == {} and api.sessions == {}
    assert api.codeword.startswith("KESTREL-")


def test_leftovers_of_a_crashed_run_are_removed_first(api: FakeApi, client: httpx.Client) -> None:
    api.documents[1] = SMOKE_FILE_NAME
    api.documents[2] = "lecture.pdf"  # the account's other files are never touched
    api.sessions[3] = "Smoke test: what is the smoke test codeword (it starts with KESTR..."
    api.sessions[4] = "Photosynthesis question..."

    assert run(client) is None

    assert api.documents == {2: "lecture.pdf"}
    assert api.sessions == {4: "Photosynthesis question..."}


@pytest.mark.parametrize(
    ("breakage", "step", "detail"),
    [
        ({"upload_status": 503}, "upload", "HTTP 503"),
        ({"upload_status": 502}, "upload", "HTTP 502"),
        ({"error_frame": True}, "chat", "error frame"),
        ({"end_with_done": False}, "chat", "without [DONE]"),
        ({"cite_the_pdf": False}, "chat", "retrieval missed it"),
        ({"answer_with_codeword": False}, "chat", "does not contain the codeword"),
    ],
)
def test_a_broken_step_fails_by_name_and_is_still_cleaned_up(
    api: FakeApi, client: httpx.Client, breakage: Dict[str, Any], step: str, detail: str
) -> None:
    for name, value in breakage.items():
        setattr(api, name, value)

    failure = run(client)

    assert failure is not None and failure.step == step and detail in failure.detail
    assert api.sessions == {}
    if "upload_status" in breakage:
        # A failed upload returns no document id, but the API kept the row: the next run removes it.
        assert list(api.documents.values()) == [SMOKE_FILE_NAME]
        api.upload_status = 200
        assert run(client) is None
    assert api.documents == {}


def test_wrong_password_stops_before_touching_anything(api: FakeApi, client: httpx.Client) -> None:
    try:
        run_full(client, "smoke@example.test", "wrong", COMMIT, wait=0)
    except SmokeFailure as failure:
        assert failure.step == "login" and "401" in failure.detail
    else:
        pytest.fail("a wrong password must fail the login step")
    assert not any(r.startswith(("GET /documents", "POST /upload")) for r in api.requests)


def test_the_old_release_answering_does_not_pass_for_the_new_one(api: FakeApi, client: httpx.Client) -> None:
    api.commit = "b3fe40e" + "0" * 33  # v0.4.0 still live while the deploy runs

    with pytest.raises(SmokeFailure, match="waiting for 8fc0eaf"):
        wait_for_health(client, COMMIT, wait_seconds=0)


def test_health_waits_until_the_new_commit_answers(api: FakeApi, client: httpx.Client) -> None:
    answers = iter(["b3fe40e" + "0" * 33, "unknown", COMMIT])
    original = api.handle

    def rolling_deploy(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "commit": next(answers)})
        return original(request)

    rolling = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(rolling_deploy))
    assert wait_for_health(rolling, COMMIT, wait_seconds=60) == "commit 8fc0eaf, tracing missing"


# --- Day 24: the tracing state on /health ---------------------------------------------------------

@pytest.mark.parametrize(("reported", "expected"), [("on", "on"), ("off", "off")])
def test_the_expected_tracing_state_passes(
    api: FakeApi, client: httpx.Client, reported: str, expected: str
) -> None:
    api.tracing = reported

    assert wait_for_health(client, COMMIT, wait_seconds=0, expect_tracing=expected) == f"commit 8fc0eaf, tracing {reported}"


@pytest.mark.parametrize(
    ("reported", "expected", "detail"),
    [
        ("off", "on", "tracing is off, expected on"),  # staging deployed with blank keys (Day 23)
        ("on", "off", "tracing is on, expected off"),  # production traced before v0.5.0
        (None, "on", "tracing is missing, expected on"),  # a release from before Day 24
    ],
)
def test_the_wrong_tracing_state_fails_the_health_step_without_waiting(
    api: FakeApi, client: httpx.Client, reported: Optional[str], expected: str, detail: str
) -> None:
    api.tracing = reported

    with pytest.raises(SmokeFailure, match=detail) as failure:
        # A long wait: the failure must come at once, because a running process never changes its tracer.
        wait_for_health(client, COMMIT, wait_seconds=600, expect_tracing=expected)

    assert failure.value.step == "health"
    assert api.requests == ["GET /health"]


def test_an_untraced_staging_fails_the_full_smoke_before_logging_in(api: FakeApi, client: httpx.Client) -> None:
    api.tracing = "off"

    with pytest.raises(SmokeFailure, match="tracing is off, expected on"):
        run_full(client, "smoke@example.test", PASSWORD, COMMIT, wait=0, expect_tracing="on")

    assert api.requests == ["GET /health"]


def test_without_an_expectation_any_tracing_state_passes(api: FakeApi, client: httpx.Client) -> None:
    # The manual production check (post-deploy.yml) passes no --expect-tracing until v0.5.0.
    api.tracing = None

    assert wait_for_health(client, COMMIT, wait_seconds=0) == "commit 8fc0eaf, tracing missing"


def test_main_without_credentials_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(smoke.EMAIL_ENV, raising=False)
    monkeypatch.delenv(smoke.PASSWORD_ENV, raising=False)

    assert smoke.main(["--base-url", "https://api.test"]) == 2


def test_main_reports_the_failed_step_and_never_prints_secrets(
    api: FakeApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    api.upload_status = 503
    real_client = httpx.Client
    monkeypatch.setattr(
        smoke.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(api.handle), **kwargs)
    )
    monkeypatch.setenv(smoke.EMAIL_ENV, "smoke@example.test")
    monkeypatch.setenv(smoke.PASSWORD_ENV, PASSWORD)

    with caplog.at_level(logging.INFO, logger="smoke"):
        code = smoke.main(["--base-url", "https://api.test", "--expect-commit", COMMIT, "--wait", "0"])

    assert code == 1
    assert "SMOKE FAILED at upload: HTTP 503" in caplog.text
    assert PASSWORD not in caplog.text and TOKEN not in caplog.text


def test_main_health_only_needs_no_credentials(
    api: FakeApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real_client = httpx.Client
    monkeypatch.setattr(
        smoke.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(api.handle), **kwargs)
    )
    monkeypatch.delenv(smoke.EMAIL_ENV, raising=False)

    with caplog.at_level(logging.INFO, logger="smoke"):
        code = smoke.main(["--base-url", "https://api.test", "--expect-commit", COMMIT, "--health-only", "--wait", "0"])

    assert code == 0 and "SMOKE PASSED" in caplog.text
    assert api.requests == ["GET /health"]


def test_main_health_only_refuses_a_traced_production(
    api: FakeApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # release.yml: --expect-tracing off until v0.5.0.
    api.tracing = "on"
    real_client = httpx.Client
    monkeypatch.setattr(
        smoke.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(api.handle), **kwargs)
    )

    with caplog.at_level(logging.INFO, logger="smoke"):
        code = smoke.main([
            "--base-url", "https://api.test", "--expect-commit", COMMIT, "--expect-tracing", "off",
            "--health-only", "--wait", "0",
        ])

    assert code == 1
    assert "SMOKE FAILED at health: tracing is on, expected off" in caplog.text
