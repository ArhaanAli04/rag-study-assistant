"""Check this environment's Langfuse keys, and show the newest trace's span tree (Day 23, O1).

    cd backend
    python -m scripts.langfuse_check                 # Langfuse auth: ok (environment development, content on)
    python -m scripts.langfuse_check --last-trace    # + the newest trace: span names, types, milliseconds,
                                                     #   token usage / cost on generations (Day 24) and the
                                                     #   prompt version a generation used (Day 25)

Reads the keys through Settings (.env locally), like the app. What it prints is meant to be pasted into
a chat or a brief, so it prints only:
- "ok" or the failure's exception class (never its message, which can echo the request);
- the environment name and whether content capture is on (switches, not secrets);
- span names, types and durations, a generation's token counts and cost (Day 24) and the name and
  version of the managed prompt it linked (Day 25). Input, output and metadata are never even requested
  from the API (``fields="core,basic,usage,prompt"``), so they can't be printed.
Never a key, the host, a URL, a span's input / output / metadata, or any other .env value.
"""
import argparse
import datetime as dt
import logging
import sys
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

import httpx
from langfuse import Langfuse
from langfuse.api.core.api_error import ApiError
from opentelemetry.sdk.trace import TracerProvider

from app.core.config import Settings, settings

logger = logging.getLogger("langfuse_check")

# Core (ids, times, parent, type) + basic (name, level, …) + usage (token counts and cost, Day 24) + prompt
# (the linked prompt's name and version, Day 25). Deliberately not "io" or "metadata": no content can be
# printed.
OBSERVATION_FIELDS = "core,basic,usage,prompt"
# The buckets the app sends (core/tracing.py, TokenUsage.as_langfuse_usage), in reading order.
USAGE_COLUMNS = (("input", "input"), ("input_cached_tokens", "cached"), ("output", "output"),
                 ("output_reasoning_tokens", "thinking"))
LOOKBACK = dt.timedelta(hours=24)
MAX_PAGES = 5
PAGE_SIZE = 100


def build_client(config: Settings) -> Langfuse:
    """An API client only: tracing off, and its own provider, so it never touches the app's."""
    return Langfuse(
        public_key=config.LANGFUSE_PUBLIC_KEY,
        secret_key=config.LANGFUSE_SECRET_KEY.get_secret_value(),
        base_url=config.LANGFUSE_HOST,
        environment=config.LANGFUSE_ENVIRONMENT,
        tracing_enabled=False,
        tracer_provider=TracerProvider(),
    )


def check_auth(client: Any, config: Settings) -> bool:
    switches = f"environment {config.LANGFUSE_ENVIRONMENT}, content {'on' if config.LANGFUSE_CAPTURE_CONTENT else 'off'}"
    try:
        projects = client.api.projects.get()
    except (ApiError, httpx.HTTPError) as exc:
        logger.info("Langfuse auth: failed (%s; %s)", type(exc).__name__, switches)
        return False
    if not projects.data:
        logger.info("Langfuse auth: failed (no project for these keys; %s)", switches)
        return False
    logger.info("Langfuse auth: ok (%s)", switches)
    return True


def _all_observations(client: Any, **filters: Any) -> List[Any]:
    found: List[Any] = []
    cursor: Optional[str] = None
    for _ in range(MAX_PAGES):
        page = client.api.observations.get_many(fields=OBSERVATION_FIELDS, limit=PAGE_SIZE, cursor=cursor, **filters)
        found.extend(page.data)
        cursor = getattr(page.meta, "cursor", None)
        if not cursor:
            break
    return found


def _millis(observation: Any) -> str:
    if observation.end_time is None:
        return "open"
    return f"{(observation.end_time - observation.start_time).total_seconds() * 1000:.0f} ms"


def _start_order(observation: Any) -> Tuple[dt.datetime, dt.datetime]:
    # Langfuse keeps times to the millisecond, so a 0 ms span (guardrail, l1_cache, decomposition) ties
    # on start time with the sibling that starts right after it; the one that ended first came first.
    # An open span (no end time) sorts after its finished siblings with the same start.
    end = observation.end_time if observation.end_time is not None else dt.datetime.max.replace(tzinfo=dt.timezone.utc)
    return observation.start_time, end


def _usage(observation: Any) -> str:
    """" | input 1200, cached 900, output 300, thinking 0, cost $0.000123" for a generation that reported
    usage (Day 24), else "". Counts and a cost only: Langfuse computes the cost from the project's model
    definition (notional on the free tier)."""
    details = getattr(observation, "usage_details", None) or {}
    if not details:
        return ""
    parts = [f"{label} {int(details.get(key, 0))}" for key, label in USAGE_COLUMNS]
    cost = getattr(observation, "total_cost", None)
    parts.append(f"cost ${cost:.6f}" if cost else "cost n/a")
    return " | " + ", ".join(parts)


def _prompt(observation: Any) -> str:
    """" | prompt chat-answer v3" for a generation linked to a managed prompt version (Day 25), else "": a
    repo copy is never linked, so its absence means the generation used the repo copy."""
    name = getattr(observation, "prompt_name", None)
    if not name:
        return ""
    return f" | prompt {name} v{getattr(observation, 'prompt_version', None)}"


def tree_lines(observations: List[Any]) -> List[str]:
    """One line per span, children indented under their parent, in start order."""
    children: Dict[Optional[str], List[Any]] = defaultdict(list)
    ids = {o.id for o in observations}
    for o in observations:
        parent = o.parent_observation_id if o.parent_observation_id in ids else None
        children[parent].append(o)
    lines: List[str] = []

    def walk(parent: Optional[str], depth: int) -> None:
        for o in sorted(children[parent], key=_start_order):
            lines.append(f"{'  ' * depth}{o.name} ({o.type.lower()}) {_millis(o)}{_usage(o)}{_prompt(o)}")
            walk(o.id, depth + 1)

    walk(None, 0)
    return lines


def show_last_trace(client: Any, config: Settings) -> bool:
    since = dt.datetime.now(dt.timezone.utc) - LOOKBACK
    try:
        roots = _all_observations(
            client, is_root_observation=True, environment=config.LANGFUSE_ENVIRONMENT, from_start_time=since,
        )
        if not roots:
            logger.info("No trace in the last 24 h for environment %s", config.LANGFUSE_ENVIRONMENT)
            return False
        newest = max(roots, key=lambda o: o.start_time)
        spans = _all_observations(client, trace_id=newest.trace_id, from_start_time=since)
    except (ApiError, httpx.HTTPError) as exc:
        logger.info("Reading the trace failed (%s)", type(exc).__name__)
        return False
    logger.info(
        "Newest trace: %s, %d spans, started %s UTC, trace id %s",
        newest.name, len(spans), newest.start_time.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        # An id, not content: the JSON logs carry the same one (Day 25), so a log line can be matched to it.
        newest.trace_id,
    )
    for line in tree_lines(spans):
        logger.info("%s", line)
    return True


def main(argv: Optional[List[str]] = None, config: Settings = settings) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--last-trace", action="store_true", help="also print the newest trace's span tree")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    # Their INFO / WARNING lines can name the host or echo a response; this script's output is pasted.
    for noisy in ("httpx", "httpcore", "langfuse"):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)

    if not config.tracing_enabled:
        logger.info("Langfuse: no keys set (tracing off)")
        return 1
    client = build_client(config)
    try:
        ok = check_auth(client, config)
        if ok and args.last_trace:
            ok = show_last_trace(client, config)
    finally:
        client.shutdown()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
