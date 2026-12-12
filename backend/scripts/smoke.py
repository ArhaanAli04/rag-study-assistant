"""Post-deploy smoke test (Day 22), run by .github/workflows/post-deploy.yml after every deploy.

    # staging: one real user path, end to end
    python -m scripts.smoke --base-url <API URL> --expect-commit <sha> --expect-tracing on   # SMOKE_EMAIL / SMOKE_PASSWORD set
    # production: /health only, waiting for the new release to answer
    python -m scripts.smoke --base-url <API URL> --expect-commit <sha> --expect-tracing off --health-only --wait 1200

Full mode, against an account that exists only for this (Decision 1A):
  health   /health answers and reports the expected commit (so the old release still answering
           during a deploy can't pass for the new one) and, with --expect-tracing, the expected
           tracing state (Day 24: an untraced staging, or a traced production before v0.5.0, fails)
  login    POST /login
  cleanup  delete what a crashed earlier run left behind: the smoke document and the smoke chats
  upload   a one-page PDF written here, holding a fresh random codeword → at least one chunk indexed
  chat     one /chat/stream turn asking for the codeword: metadata → token… → message_id → [DONE],
           the smoke PDF among the sources, the codeword in the answer
  delete   the chat and the document (always attempted, also after a failure)

The codeword makes every upload unique: an identical re-upload would be "unchanged" and never
re-indexed (I6), and without a doc_version bump the repeated question would be replayed from the
semantic cache without running generation.

Stdlib + httpx, no import of `app` (it runs in a bare CI job). Never prints the password, the token or
a URL that carries it (/chat/stream takes ?token=). Exit 0 = every step ok, 1 = a step failed (named in
the output), 2 = bad arguments or missing credentials.
"""
import argparse
import json
import logging
import os
import secrets
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

import httpx

logger = logging.getLogger("smoke")

EMAIL_ENV = "SMOKE_EMAIL"
PASSWORD_ENV = "SMOKE_PASSWORD"
SMOKE_FILE_NAME = "smoke-test.pdf"
# Session titles are the first 60 characters of the first question, so this prefix finds old smoke chats.
QUESTION_PREFIX = "Smoke test:"
REQUEST_TIMEOUT_SECONDS = 120.0
HEALTH_POLL_SECONDS = 10.0


class SmokeFailure(Exception):
    def __init__(self, step: str, detail: str) -> None:
        super().__init__(f"{step}: {detail}")
        self.step = step
        self.detail = detail


@dataclass
class SmokeState:
    token: Optional[str] = None
    document_id: Optional[int] = None
    session_id: Optional[int] = None


def new_codeword() -> str:
    return f"KESTREL-{secrets.token_hex(3).upper()}"


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(lines: List[str]) -> bytes:
    """A valid one-page PDF with `lines` in Helvetica, written by hand (no PDF library in CI)."""
    content = "BT /F1 12 Tf 72 720 Td 16 TL " + " ".join(f"({_pdf_escape(line)}) Tj T*" for line in lines) + " ET"
    stream = content.encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    return bytes(out)


def smoke_document(codeword: str) -> bytes:
    return build_pdf([
        "Post-deploy smoke test document.",
        f"The smoke test codeword is {codeword}.",
        "This file is uploaded and deleted again by the post-deploy check.",
    ])


# Names the codeword's shape, never the codeword: the answer can only contain it if retrieval found the
# PDF. The same question every run is fine: the upload bumps doc_version, so no cached answer matches.
SMOKE_QUESTION = f"{QUESTION_PREFIX} what is the smoke test codeword (it starts with KESTREL) in my documents?"


def run_step(name: str, action: Callable[[], str]) -> None:
    started = time.perf_counter()
    try:
        detail = action()
    except SmokeFailure:
        logger.error("%-8s FAIL   %6.0f ms", name, (time.perf_counter() - started) * 1000)
        raise
    except httpx.HTTPError as error:
        logger.error("%-8s FAIL   %6.0f ms", name, (time.perf_counter() - started) * 1000)
        # Only the type: an httpx error's text can contain the request URL, and /chat/stream's carries the token.
        raise SmokeFailure(name, f"request failed ({type(error).__name__})") from None
    logger.info("%-8s ok     %6.0f ms  %s", name, (time.perf_counter() - started) * 1000, detail)


def expect_status(step: str, response: httpx.Response, *expected: int) -> None:
    if response.status_code not in expected:
        raise SmokeFailure(step, f"HTTP {response.status_code} (expected {', '.join(map(str, expected))})")


def check_tracing(body: Dict[str, Any], expect_tracing: Optional[str]) -> str:
    """The release's tracing state against the expected one (Day 24). Checked once the right commit
    answers, and failed at once: a running process doesn't change its tracer, so waiting can't help."""
    tracing = str(body.get("tracing", "missing"))
    if expect_tracing is not None and tracing != expect_tracing:
        raise SmokeFailure("health", f"tracing is {tracing}, expected {expect_tracing}")
    return tracing


def wait_for_health(
    client: httpx.Client, expect_commit: Optional[str], wait_seconds: float, expect_tracing: Optional[str] = None
) -> str:
    """Poll /health until it answers 200 with the expected commit, or `wait_seconds` pass; then check
    its tracing state if one is expected."""
    deadline = time.monotonic() + wait_seconds
    last = "no answer"
    while True:
        try:
            response = client.get("/health")
            if response.status_code == 200:
                body = response.json()
                commit = str(body.get("commit", "missing"))
                if expect_commit is None or commit.lower() == expect_commit.lower():
                    return f"commit {commit[:7]}, tracing {check_tracing(body, expect_tracing)}"
                last = f"answers with commit {commit[:7]}, waiting for {expect_commit[:7]}"
            else:
                last = f"HTTP {response.status_code}"
        except httpx.HTTPError as error:
            last = type(error).__name__
        except json.JSONDecodeError:
            last = "a body that isn't JSON"
        if time.monotonic() >= deadline:
            raise SmokeFailure("health", f"after {wait_seconds:.0f} s: {last}")
        time.sleep(HEALTH_POLL_SECONDS)


def auth(state: SmokeState) -> Dict[str, str]:
    return {"Authorization": f"Bearer {state.token}"}


def login(client: httpx.Client, state: SmokeState, email: str, password: str) -> str:
    response = client.post("/login", data={"username": email, "password": password})
    expect_status("login", response, 200)
    state.token = response.json().get("access_token")
    if not state.token:
        raise SmokeFailure("login", "no access_token in the response")
    return "token received"


def cleanup_leftovers(client: httpx.Client, state: SmokeState) -> str:
    documents = client.get("/documents", headers=auth(state))
    expect_status("cleanup", documents, 200)
    stale_docs = [d["id"] for d in documents.json() if d.get("filename") == SMOKE_FILE_NAME]
    for doc_id in stale_docs:
        expect_status("cleanup", client.delete(f"/documents/{doc_id}", headers=auth(state)), 200)
    sessions = client.get("/sessions", headers=auth(state))
    expect_status("cleanup", sessions, 200)
    stale_sessions = [s["id"] for s in sessions.json() if str(s.get("title", "")).startswith(QUESTION_PREFIX)]
    for session_id in stale_sessions:
        expect_status("cleanup", client.delete(f"/sessions/{session_id}", headers=auth(state)), 200)
    return f"{len(stale_docs)} old document(s), {len(stale_sessions)} old chat(s) removed"


def upload(client: httpx.Client, state: SmokeState, codeword: str) -> str:
    files = {"file": (SMOKE_FILE_NAME, smoke_document(codeword), "application/pdf")}
    response = client.post("/upload", headers=auth(state), files=files)
    expect_status("upload", response, 200)
    body = response.json()
    state.document_id = body.get("document_id")
    if body.get("status") not in ("new", "changed", "reindexed"):
        raise SmokeFailure("upload", f"status {body.get('status')!r}, expected a freshly indexed file")
    if int(body.get("chunks_indexed", 0)) < 1:
        raise SmokeFailure("upload", "no chunk was indexed")
    return f"status {body['status']}, {body['chunks_indexed']} chunk(s)"


def chat(client: httpx.Client, state: SmokeState, codeword: str) -> str:
    params: Dict[str, Any] = {
        "query": SMOKE_QUESTION, "session_id": 0, "mode": "quick", "token": state.token,
    }
    frames: List[str] = []
    answer: List[str] = []
    sources: List[Dict[str, Any]] = []
    done = False
    with client.stream("GET", "/chat/stream", params=params) as response:
        if response.status_code != 200:
            response.read()
            raise SmokeFailure("chat", f"HTTP {response.status_code}")
        # Read to the end, never break at [DONE]: httpx only reuses a connection whose body was read.
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            payload = line[len("data: "):]
            if payload == "[DONE]":
                done = True
                continue
            try:
                frame = json.loads(payload)
            except json.JSONDecodeError:
                raise SmokeFailure("chat", "a frame that isn't JSON") from None
            kind = frame.get("type")
            frames.append(str(kind))
            if kind == "metadata":
                data = frame.get("data", {})
                state.session_id = data.get("session_id")
                sources = list(data.get("sources", []))
            elif kind == "token":
                answer.append(str(frame.get("data", "")))
            elif kind == "error":
                raise SmokeFailure("chat", f"error frame: {str(frame.get('data'))[:200]}")
    if not done:
        raise SmokeFailure("chat", "the stream ended without [DONE]")
    if not frames or frames[0] != "metadata" or "token" not in frames or frames[-1] != "message_id":
        raise SmokeFailure("chat", f"frame order {compress(frames)}, expected metadata → token… → message_id")
    if not any(source.get("file_name") == SMOKE_FILE_NAME for source in sources):
        raise SmokeFailure("chat", f"{SMOKE_FILE_NAME} is not among the {len(sources)} source(s): retrieval missed it")
    text = "".join(answer)
    if codeword not in text:
        raise SmokeFailure("chat", f"the answer ({len(text)} chars) does not contain the codeword")
    return f"{len(text)} chars, {len(sources)} source(s), codeword found"


def compress(frames: List[str]) -> str:
    """["metadata", "token", "token", "message_id"] → "metadata token×2 message_id"."""
    parts: List[str] = []
    for kind in frames:
        if parts and parts[-1].split("×")[0] == kind:
            name, _, count = parts[-1].partition("×")
            parts[-1] = f"{name}×{int(count or 1) + 1}"
        else:
            parts.append(kind)
    return " ".join(parts) or "none"


def delete_created(client: httpx.Client, state: SmokeState) -> str:
    removed: List[str] = []
    if state.session_id is not None:
        expect_status("delete", client.delete(f"/sessions/{state.session_id}", headers=auth(state)), 200)
        removed.append("chat")
    if state.document_id is not None:
        expect_status("delete", client.delete(f"/documents/{state.document_id}", headers=auth(state)), 200)
        removed.append("document")
    return " and ".join(removed) + " removed" if removed else "nothing to remove"


def run_full(
    client: httpx.Client,
    email: str,
    password: str,
    expect_commit: Optional[str],
    wait: float,
    expect_tracing: Optional[str] = None,
) -> None:
    state = SmokeState()
    codeword = new_codeword()
    run_step("health", lambda: wait_for_health(client, expect_commit, wait, expect_tracing))
    run_step("login", lambda: login(client, state, email, password))
    first_failure: Optional[SmokeFailure] = None
    try:
        run_step("cleanup", lambda: cleanup_leftovers(client, state))
        run_step("upload", lambda: upload(client, state, codeword))
        run_step("chat", lambda: chat(client, state, codeword))
    except SmokeFailure as failure:
        first_failure = failure
    # Always, also after a failure. If it fails too, the next run's cleanup step removes what is left,
    # and the earlier failure is the one worth reporting.
    try:
        run_step("delete", lambda: delete_created(client, state))
    except SmokeFailure as failure:
        first_failure = first_failure or failure
    if first_failure is not None:
        raise first_failure


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--expect-commit", help="full sha the service must report on /health")
    parser.add_argument("--health-only", action="store_true", help="production: /health only")
    parser.add_argument("--wait", type=float, default=90.0, help="seconds to wait for /health (default 90)")
    parser.add_argument(
        "--expect-tracing", choices=["on", "off"],
        help="the tracing state /health must report (staging: on; production: off until v0.5.0)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    # httpx logs every request URL at INFO, and the chat URL carries ?token=.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    email = os.environ.get(EMAIL_ENV, "")
    password = os.environ.get(PASSWORD_ENV, "")
    if not args.health_only and not (email and password):
        logger.error("Set %s and %s first (never printed).", EMAIL_ENV, PASSWORD_ENV)
        return 2

    logger.info("Smoke against %s (%s)", args.base_url.rstrip("/"), "health only" if args.health_only else "full")
    try:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=REQUEST_TIMEOUT_SECONDS) as client:
            if args.health_only:
                run_step("health", lambda: wait_for_health(client, args.expect_commit, args.wait, args.expect_tracing))
            else:
                run_full(client, email, password, args.expect_commit, args.wait, args.expect_tracing)
    except SmokeFailure as failure:
        logger.error("SMOKE FAILED at %s: %s", failure.step, failure.detail)
        return 1
    logger.info("SMOKE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
