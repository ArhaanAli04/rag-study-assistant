"""Prompt management (Day 25): the app's prompts as versioned Langfuse prompts, with the repo copy as
the source of truth and the fallback.

Governance (docs/runbooks/deploy.md, "Prompts"): the repo copy is what gets reviewed, evaluated and
committed; `scripts/sync_prompts.py` pushes it to each Langfuse project and is the only thing that sets
the `production` label. A version edited in the Langfuse UI lives under another label, for experiments.

Three rules this module enforces, so a caller can't get them wrong:
- **No network on the request path.** `PromptRegistry.get` reads memory only. Fetches run in background
  threads: all prompts at startup (`warm`), then a refresh once a prompt is older than the cache TTL.
  Until a prompt has been fetched, and while Langfuse is failing, the repo copy is served.
- **A served version must keep its contract.** Code depends on exact strings in some prompts (the strict
  refusal sentence, `NOT_COVERED`, the concept-map JSON keys, the quiz line format) and on the variables
  it fills. Each `PromptSpec` lists them explicitly; a fetched version that breaks one is rejected
  (WARNING once per version) and the repo copy is served instead.
- **Single-pass rendering.** `{{name}}` placeholders are replaced in one pass and only for declared
  names, so user text that contains `{{context}}` is never expanded.
"""
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Literal, Mapping, Optional, Protocol, Set, Tuple

from app.core.tracing import FetchedPrompt, PromptUnavailable, Tracer

logger = logging.getLogger("rag_assistant.prompts")

PromptSource = Literal["langfuse", "repo"]
REPO_VERSION = "repo"
# The label every deployed service reads; only scripts/sync_prompts.py sets it.
PRODUCTION_LABEL = "production"
# After a failed fetch, ask Langfuse again only after this long: an outage must not cost every request
# (or every refresh) a fetch timeout.
RETRY_AFTER_SECONDS = 60.0
# close() waits this long in total for fetches still running (each is bounded by the SDK's timeout).
CLOSE_TIMEOUT_SECONDS = 5.0

_VARIABLE = re.compile(r"\{\{(\w+)\}\}")


def template_variables(template: str) -> Set[str]:
    return set(_VARIABLE.findall(template))


def render(template: str, values: Mapping[str, Any]) -> str:
    """Replace each ``{{name}}`` whose name is in ``values``, in one pass: a value's own text is never
    scanned again, so a document or a question containing ``{{topic}}`` stays as written."""
    return _VARIABLE.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template)


@dataclass(frozen=True)
class ConfigRule:
    """One string the code reads from a prompt's config: where it is (dotted path), the variables it may
    contain, and the literals it must contain."""

    path: str
    variables: Tuple[str, ...] = ()
    literals: Tuple[str, ...] = ()


@dataclass(frozen=True)
class PromptSpec:
    """A managed prompt: its repo copy (``text`` + ``config``) and its contract.

    ``variables`` are filled by code and must each appear in the text (a version without ``{{query}}``
    would never see the query) and no other ``{{name}}`` may appear (it would reach the model as is).
    ``literals`` are strings code depends on and must stay in the text. ``config_rules`` do the same for
    the strings code reads from the config.
    """

    name: str
    text: str
    config: Mapping[str, Any] = field(default_factory=dict)
    variables: Tuple[str, ...] = ()
    literals: Tuple[str, ...] = ()
    config_rules: Tuple[ConfigRule, ...] = ()


def config_value(config: Mapping[str, Any], path: str) -> Any:
    value: Any = config
    for key in path.split("."):
        if not isinstance(value, Mapping) or key not in value:
            return None
        value = value[key]
    return value


class PromptContractError(ValueError):
    """A served version the app can't use: it breaks its prompt's contract, or its data can't even be
    read as a text prompt. The registry treats it as a rejected version (repo copy served, one warning)."""

    def __init__(self, problems: List[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


# What reading malformed served data can raise (a config that isn't a mapping all the way down, a value
# without the expected type). Converted to PromptContractError, so a bad version is a rejection, never
# an exception that ends the refresh thread.
_UNREADABLE_VERSION_ERRORS = (TypeError, ValueError, KeyError, AttributeError)


def contract_violations(spec: PromptSpec, text: Any, config: Any) -> List[str]:
    """Why a served version can't be used, or [] if it can. Explicit and per prompt: see each PromptSpec."""
    if not isinstance(text, str) or not text.strip():
        return ["not a text prompt"]
    problems: List[str] = []
    found = template_variables(text)
    problems += [f"missing variable {{{{{name}}}}}" for name in spec.variables if name not in found]
    problems += [f"unknown variable {{{{{name}}}}}" for name in sorted(found - set(spec.variables))]
    problems += [f"missing text {literal!r}" for literal in spec.literals if literal not in text]
    if spec.config_rules and not isinstance(config, Mapping):
        return problems + ["config is not an object"]
    for rule in spec.config_rules:
        value = config_value(config, rule.path)
        if not isinstance(value, str) or not value.strip():
            problems.append(f"config {rule.path} missing or empty")
            continue
        unknown = template_variables(value) - set(rule.variables)
        problems += [f"config {rule.path}: unknown variable {{{{{name}}}}}" for name in sorted(unknown)]
        problems += [f"config {rule.path}: missing text {literal!r}" for literal in rule.literals if literal not in value]
    return problems


@dataclass(frozen=True)
class ResolvedPrompt:
    """The prompt a call uses: the Langfuse version, or the repo copy."""

    name: str
    text: str
    config: Mapping[str, Any]
    source: PromptSource
    version: Optional[int] = None
    matches_repo: bool = True
    # The SDK's prompt object, passed to a generation span so Langfuse links the two; None for the repo
    # copy (a local copy is not a Langfuse version, and the SDK never links one).
    link: Any = None

    def render(self, **values: Any) -> str:
        return render(self.text, values)

    def config_text(self, path: str, **values: Any) -> str:
        value = config_value(self.config, path)
        if not isinstance(value, str):
            # Unreachable for a served version (the contract checked it) or a repo copy (tested).
            raise KeyError(f"prompt {self.name}: config {path} is not a string")
        return render(value, values)

    def span_metadata(self) -> Dict[str, Any]:
        return {
            "prompt_name": self.name,
            "prompt_version": self.version if self.version is not None else REPO_VERSION,
            "prompt_source": self.source,
            "prompt_matches_repo": self.matches_repo,
        }


def accept_version(spec: PromptSpec, fetched: FetchedPrompt) -> ResolvedPrompt:
    """The served version as a ResolvedPrompt, or PromptContractError saying why it can't be used."""
    try:
        problems = contract_violations(spec, fetched.text, fetched.config)
        if problems:
            raise PromptContractError(problems)
        text = str(fetched.text)
        # Langfuse's default config is {}; anything that isn't an object counts as none (only prompts
        # without config rules get this far with one).
        config = dict(fetched.config) if isinstance(fetched.config, Mapping) else {}
        matches = text == spec.text and config == dict(spec.config)
    except PromptContractError:
        raise
    except _UNREADABLE_VERSION_ERRORS as exc:
        raise PromptContractError([f"unreadable version ({type(exc).__name__})"]) from exc
    return ResolvedPrompt(
        name=spec.name, text=text, config=config, source="langfuse",
        version=fetched.version, matches_repo=matches, link=fetched.link,
    )


def repo_prompt(spec: PromptSpec) -> ResolvedPrompt:
    return ResolvedPrompt(name=spec.name, text=spec.text, config=spec.config, source="repo")


class Prompts(Protocol):
    def get(self, name: str) -> ResolvedPrompt: ...

    def warm(self) -> None: ...

    def close(self) -> None: ...


class LocalPrompts:
    """The repo copies only: tests, the eval (its results belong to a commit, not to whatever a label
    points at today), scripts, and the app when tracing is off."""

    def __init__(self, specs: Iterable[PromptSpec]) -> None:
        self._specs = {spec.name: spec for spec in specs}

    def get(self, name: str) -> ResolvedPrompt:
        return repo_prompt(self._specs[name])

    def warm(self) -> None:
        return None

    def close(self) -> None:
        return None


def _start_daemon_thread(task: Callable[[], None]) -> threading.Thread:
    # Daemon: a fetch stuck on the network never keeps the process alive; close() still waits for it.
    thread = threading.Thread(target=task, name="prompt-refresh", daemon=True)
    thread.start()
    return thread


@dataclass
class _Entry:
    prompt: Optional[ResolvedPrompt] = None  # the last accepted Langfuse version
    fetched_at: Optional[float] = None
    failed_at: Optional[float] = None
    in_flight: bool = False
    # The current outage has been reported: one WARNING per prompt per outage, not one per retry.
    outage_reported: bool = False


class PromptRegistry:
    """Langfuse-served prompts with the repo copies as fallback; see the module docstring for the rules.

    ``spawn`` runs a fetch in the background and may return its thread (the default starts a daemon
    thread), which ``close`` waits for; tests pass a runner they control. ``clock`` is monotonic seconds.
    """

    def __init__(
        self,
        tracer: Tracer,
        specs: Iterable[PromptSpec],
        *,
        label: str,
        cache_ttl_seconds: float,
        spawn: Callable[[Callable[[], None]], Optional[threading.Thread]] = _start_daemon_thread,
        clock: Callable[[], float] = time.monotonic,
        retry_after_seconds: float = RETRY_AFTER_SECONDS,
    ) -> None:
        self._tracer = tracer
        self._specs = {spec.name: spec for spec in specs}
        self._label = label
        self._ttl = cache_ttl_seconds
        self._spawn = spawn
        self._clock = clock
        self._retry_after = retry_after_seconds
        self._entries: Dict[str, _Entry] = {name: _Entry() for name in self._specs}
        self._lock = threading.Lock()
        self._reported: Set[Tuple[str, Optional[int], str]] = set()
        self._threads: List[threading.Thread] = []
        self._closed = False

    def warm(self) -> None:
        """Fetch every prompt in the background (called once at startup); returns at once."""
        for name in self._specs:
            self._refresh_if_due(name)

    def close(self) -> None:
        """Stop refreshing (Services.close, before the tracer shuts down): no fetch starts after this,
        and fetches still running get up to CLOSE_TIMEOUT_SECONDS in total to finish. get() keeps
        answering from memory."""
        with self._lock:
            self._closed = True
            threads, self._threads = self._threads, []
        deadline = time.monotonic() + CLOSE_TIMEOUT_SECONDS
        for thread in threads:
            thread.join(timeout=max(deadline - time.monotonic(), 0.0))
        still_running = sum(thread.is_alive() for thread in threads)
        if still_running:
            logger.warning("%d prompt fetch(es) still running at shutdown; left to the daemon threads", still_running)

    def get(self, name: str) -> ResolvedPrompt:
        """The prompt to use now, from memory: the last accepted Langfuse version, else the repo copy.
        Starts a background refresh when the cached version is older than the TTL."""
        spec = self._specs[name]
        self._refresh_if_due(name)
        with self._lock:
            served = self._entries[name].prompt
        return served if served is not None else repo_prompt(spec)

    def _refresh_if_due(self, name: str) -> None:
        now = self._clock()
        with self._lock:
            entry = self._entries[name]
            if self._closed or entry.in_flight:
                return
            if entry.failed_at is not None and now - entry.failed_at < self._retry_after:
                return
            if entry.fetched_at is not None and now - entry.fetched_at < self._ttl:
                return
            entry.in_flight = True
        thread = self._spawn(lambda: self._fetch(name))
        if thread is not None:
            with self._lock:
                self._threads = [t for t in self._threads if t.is_alive()] + [thread]

    def _fetch(self, name: str) -> None:
        spec = self._specs[name]
        accepted: Optional[ResolvedPrompt] = None
        unavailable: Optional[PromptUnavailable] = None
        try:
            fetched = self._tracer.fetch_prompt(name, label=self._label)
            if isinstance(fetched, PromptUnavailable):
                unavailable = fetched
            else:
                accepted = self._check(spec, fetched)
        finally:
            report_outage = False
            serving_last_good = False
            with self._lock:
                entry = self._entries[name]
                entry.in_flight = False
                now = self._clock()
                if unavailable is not None:
                    entry.failed_at = now
                    report_outage = not entry.outage_reported
                    entry.outage_reported = True
                    if unavailable.reason == "missing":
                        # The label was removed (or never set): nothing in Langfuse to serve any more.
                        # A network error keeps the last good version instead.
                        entry.prompt = None
                    serving_last_good = entry.prompt is not None
                else:
                    entry.failed_at = None
                    entry.outage_reported = False
                    entry.fetched_at = now
                    # A rejected version drops any earlier accepted one: the label now points elsewhere,
                    # and the repo copy is the safe answer until it points at a valid version again.
                    entry.prompt = accepted
            if report_outage and unavailable is not None:
                self._report_outage(name, unavailable, serving_last_good)

    def _report_outage(self, name: str, unavailable: PromptUnavailable, serving_last_good: bool) -> None:
        if unavailable.reason == "missing":
            # The sync script sets only `production`, so it is the fix only for that label; any other
            # label (an experiment a dev shell reads) is set by hand in the Langfuse UI.
            hint = (
                "not synced yet: python -m scripts.sync_prompts --apply" if self._label == PRODUCTION_LABEL
                else "add the label to a version in the Langfuse UI, or unset LANGFUSE_PROMPT_LABEL"
            )
            logger.warning(
                "Prompt %s has no version labelled %s in this Langfuse project (%s); serving the repo copy",
                name, self._label, hint,
            )
            return
        logger.warning(
            "Prompt %s could not be fetched from Langfuse (%s); serving %s until it can", name,
            unavailable.reason, "the last good version" if serving_last_good else "the repo copy",
        )

    def _check(self, spec: PromptSpec, fetched: FetchedPrompt) -> Optional[ResolvedPrompt]:
        try:
            accepted = accept_version(spec, fetched)
        except PromptContractError as exc:
            # Rejected: the repo copy is served, and the refresh carries on as after any successful fetch
            # (the next one after the TTL may bring a valid version).
            self._report_once(
                spec.name, fetched.version, "rejected",
                "Prompt %s version %s (label %s) breaks its contract, serving the repo copy: %s",
                spec.name, fetched.version, self._label, exc,
            )
            return None
        if not accepted.matches_repo:
            self._report_once(
                spec.name, fetched.version, "drift",
                "Prompt %s version %s (label %s) differs from the repo copy (synced from another commit, "
                "or edited in Langfuse)", spec.name, fetched.version, self._label,
            )
        return accepted

    def _report_once(self, name: str, version: Optional[int], kind: str, message: str, *args: Any) -> None:
        key = (name, version, kind)
        with self._lock:
            if key in self._reported:
                return
            self._reported.add(key)
        logger.warning(message, *args)
