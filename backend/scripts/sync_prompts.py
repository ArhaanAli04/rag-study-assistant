"""Push the committed repo copies of the managed prompts to Langfuse as `production` (Day 25).

    cd backend
    python -m scripts.sync_prompts            # dry run: each prompt is unchanged / differs / missing
    python -m scripts.sync_prompts --apply    # create a new version, labelled production, for each one that isn't unchanged

Governance (docs/runbooks/deploy.md, "Prompts"): the repo copy in app/generation/prompt_specs.py is the
source of truth, and this script is the only thing that sets the `production` label. It pushes only
committed text: with uncommitted changes to the prompt module, --apply refuses. Each new version's
commit message names the git commit it came from, so a version in Langfuse leads back to its review.

The project is the one whose keys this shell has (Settings: real environment variables first, then
.env), exactly like the app. Output is meant to be pasted into a chat or a brief, so it prints only the
project's name, prompt names, versions, labels, the git commit and the failure's exception class: never
a key, the host, a URL, or a prompt's text.
"""
import argparse
import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Literal, Optional

import httpx
from langfuse.api import NotFoundError
from langfuse.api.core.api_error import ApiError

from app.core.config import Settings, settings
from app.core.prompts import PromptSpec, contract_violations
from app.generation.prompt_specs import PROMPT_SPECS
from scripts.langfuse_check import build_client

logger = logging.getLogger("sync_prompts")

PRODUCTION = "production"
PROMPT_MODULE = Path(__file__).resolve().parents[1] / "app" / "generation" / "prompt_specs.py"
FETCH_TIMEOUT_SECONDS = 10

Status = Literal["unchanged", "differs", "missing"]


@dataclass(frozen=True)
class Comparison:
    spec: PromptSpec
    status: Status
    production_version: Optional[int]


class SyncRefused(Exception):
    """--apply can't run: the reason is printed as is (it holds no secret)."""


def git_commit() -> str:
    """The short commit the repo copies come from; refuses if the prompt module has uncommitted changes."""
    try:
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", str(PROMPT_MODULE)],
            capture_output=True, text=True, check=True, cwd=PROMPT_MODULE.parent,
        ).stdout.strip()
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True, cwd=PROMPT_MODULE.parent,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SyncRefused(f"git is not available here ({type(exc).__name__}); only committed prompts are pushed") from exc
    if dirty:
        raise SyncRefused("app/generation/prompt_specs.py has uncommitted changes: commit them first")
    return commit


def compare(client: Any, spec: PromptSpec) -> Comparison:
    try:
        served = client.get_prompt(
            spec.name, label=PRODUCTION, type="text", cache_ttl_seconds=0, max_retries=1,
            fetch_timeout_seconds=FETCH_TIMEOUT_SECONDS,
        )
    except NotFoundError:
        return Comparison(spec, "missing", None)
    same = served.prompt == spec.text and dict(served.config or {}) == dict(spec.config)
    return Comparison(spec, "unchanged" if same else "differs", served.version)


def describe(comparison: Comparison) -> str:
    if comparison.status == "missing":
        return f"{comparison.spec.name}: missing (no {PRODUCTION} version)"
    if comparison.status == "unchanged":
        return f"{comparison.spec.name}: unchanged ({PRODUCTION} v{comparison.production_version} is the repo copy)"
    return f"{comparison.spec.name}: differs from {PRODUCTION} v{comparison.production_version}"


def push(client: Any, comparison: Comparison, commit: str) -> int:
    created = client.create_prompt(
        name=comparison.spec.name,
        prompt=comparison.spec.text,
        config=dict(comparison.spec.config),
        labels=[PRODUCTION],
        type="text",
        commit_message=f"scripts.sync_prompts from commit {commit}",
    )
    return int(created.version)


def project_name(client: Any) -> str:
    projects = client.api.projects.get().data
    return projects[0].name if projects else "(no project for these keys)"


def run(client: Any, apply: bool, config: Settings) -> int:
    for spec in PROMPT_SPECS:  # a repo copy that breaks its own contract must never be pushed (tests keep this true)
        problems = contract_violations(spec, spec.text, spec.config)
        if problems:
            logger.info("%s: the repo copy breaks its own contract (%s); nothing pushed", spec.name, "; ".join(problems))
            return 1
    commit = git_commit() if apply else None
    logger.info(
        "Langfuse project %s (environment %s), label %s%s",
        project_name(client), config.LANGFUSE_ENVIRONMENT, PRODUCTION, f", repo commit {commit}" if commit else "",
    )
    comparisons = [compare(client, spec) for spec in PROMPT_SPECS]
    to_push = [c for c in comparisons if c.status != "unchanged"]
    for comparison in comparisons:
        if not apply or comparison.status == "unchanged":
            logger.info("%s", describe(comparison))
            continue
        version = push(client, comparison, str(commit))
        logger.info("%s -> created v%d, labelled %s, from commit %s", describe(comparison), version, PRODUCTION, commit)
    if not apply:
        logger.info(
            "Dry run: %d to push, %d unchanged.%s", len(to_push), len(comparisons) - len(to_push),
            " Run with --apply to push them." if to_push else "",
        )
    return 0


def main(argv: Optional[List[str]] = None, config: Settings = settings) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help=f"create the new versions and label them {PRODUCTION}")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    # Their INFO / WARNING lines can name the host or echo a response; this script's output is pasted.
    for noisy in ("httpx", "httpcore", "langfuse"):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)

    if not config.tracing_enabled:
        logger.info("Langfuse: no keys set in this shell or .env; nothing to sync")
        return 1
    client = build_client(config)
    try:
        return run(client, args.apply, config)
    except SyncRefused as exc:
        logger.info("Refused: %s", exc)
        return 1
    except (ApiError, httpx.HTTPError) as exc:
        logger.info("Langfuse request failed (%s); nothing more was pushed", type(exc).__name__)
        return 1
    finally:
        client.shutdown()


if __name__ == "__main__":
    sys.exit(main())
