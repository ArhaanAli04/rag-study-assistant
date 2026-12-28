"""Every environment variable the backend reads: typed, validated once at import, in one place.

Precedence (pydantic-settings): real environment variables > the repo-root .env > defaults below.
Render and CI set real variables; locally the root .env fills in the rest.
"""
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Absolute, because the CWD differs between uvicorn (backend/), pytest (repo root or a temp dir)
# and Docker (/app/backend). A missing file is skipped, which is what Docker and CI need.
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
BACKEND_DIR = Path(__file__).resolve().parents[2]

POSTGRES_SCHEME = "postgresql+psycopg"

# B9 (Day 12): 3.5 Flash-Lite allows 500 requests a day on the free tier (2.5 Flash-Lite: 20) and passed
# the generation eval's absolute gate. Set GEMINI_GENERATION_MODEL to override (or roll back) without a deploy.
DEFAULT_GENERATION_MODEL = "gemini-3.5-flash-lite"
DEFAULT_REDIS_URL = "redis://localhost:6379/0"
DEFAULT_SEMANTIC_CACHE_REDIS_URL = "redis://localhost:6379/1"
DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:3000,http://localhost:8000,https://rag-study-assistant-chi.vercel.app"
)
# A pattern this broad would allow every site on the web, so a pattern that matches it is refused.
UNRELATED_ORIGIN_PROBE = "https://example.com"
# Langfuse Cloud's EU region (Day 23, Decision 4A).
DEFAULT_LANGFUSE_HOST = "https://cloud.langfuse.com"
# Langfuse's own rule for environment names; it rejects others when traces arrive, silently for us.
LANGFUSE_ENVIRONMENT_PATTERN = re.compile(r"^(?!langfuse)[a-z0-9_-]{1,40}$")
# Langfuse prompt labels: lowercase letters, digits, '-', '_', '.'.
LANGFUSE_PROMPT_LABEL_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,35}$")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    # SecretStr: repr(settings), tracebacks and log lines show ********** instead of the key;
    # reading the value takes an explicit, greppable .get_secret_value().
    GEMINI_API_KEY: SecretStr
    # The answer, topic-tag and concept-map model (B9): one setting so a quota or quality change
    # is an env var on Render, not a code change in three classes.
    GEMINI_GENERATION_MODEL: str = DEFAULT_GENERATION_MODEL
    # Empty means web search is off: WebSearchClient refuses and retrieval skips web chunks.
    TAVILY_API_KEY: SecretStr = SecretStr("")
    # The switch for local checks (Day 17): Windows PowerShell can't hold an empty variable
    # (`$env:TAVILY_API_KEY = ""` deletes it), so "no key" fell back to .env's real one and a "web
    # off" run made 21 live Tavily searches. false = no web client call anywhere in retrieval.
    WEB_SEARCH_ENABLED: bool = True
    # The Gemini reranker (R1, Day 28), one call before each chat answer. Off: on the free tier only 40 of 101
    # turns were reranked within its 2.5 s. docs/briefs/day28.md lists what must happen before it goes on.
    RERANK_ENABLED: bool = False

    JWT_SECRET_KEY: SecretStr
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_MINUTES: int = 60 * 24 * 7

    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: SecretStr
    GOOGLE_REDIRECT_URI: str

    # Optional rather than defaulted: the semantic cache falls back to REDIS_URL only when it is
    # actually set, so "unset" must stay distinguishable from "set to the default".
    REDIS_URL: str | None = None
    SEMANTIC_CACHE_REDIS_URL: str | None = None

    BASE_URL: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:3000"
    # A comma-separated string, not list[str]: pydantic-settings parses list fields as JSON.
    ALLOWED_ORIGINS: str = DEFAULT_ALLOWED_ORIGINS
    # Day 21: staging only. Vercel preview URLs differ per branch and deployment, so the staging API
    # accepts this project's preview hosts by pattern. Empty (production, dev) = exact list only.
    # The pattern is a security boundary: *.vercel.app subdomains can be claimed by anyone.
    ALLOWED_ORIGIN_REGEX: str = ""

    # Set by Render on every deploy (all runtimes, Docker included): the deployed commit. /health
    # reports it, so the post-deploy check can tell the new release from the old one still
    # answering (Day 22). Public, not a secret; empty everywhere else.
    RENDER_GIT_COMMIT: str = ""

    # Langfuse Cloud tracing (O1, Day 23). One project per environment (rag-dev / rag-staging /
    # rag-prod), so a leaked dev or staging key can't read production traces. Both keys empty = tracing
    # off (tests, CI, the eval): nothing is built and nothing is sent.
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: SecretStr = SecretStr("")
    LANGFUSE_HOST: str = DEFAULT_LANGFUSE_HOST
    LANGFUSE_ENVIRONMENT: str = "development"
    # Off unless set: the question, retrieved passages, prompt and answer are user data, so only
    # environments that opt in send them (dev and staging, owner's approval). Off, traces keep ids,
    # scores, counts and timings, and each content field becomes its length.
    LANGFUSE_CAPTURE_CONTENT: bool = False
    # Prompt management (Day 25). Every deployed service reads `production` in its own project (Decision
    # 2B: the projects already separate the environments); only a dev shell sets another label, e.g.
    # `experiment`, to try a version edited in the Langfuse UI. Only scripts/sync_prompts.py sets
    # `production`. The TTL is how old a fetched prompt may get before a background refresh.
    LANGFUSE_PROMPT_LABEL: str = "production"
    LANGFUSE_PROMPT_CACHE_TTL: int = Field(default=60, ge=5, le=3600)

    # Day 25: "json" = one object per line (ts, level, logger, message, request_id, trace_id), what the
    # Docker image sets for Render; "text" keeps the venv console readable. Literal, so a typo fails
    # startup instead of silently logging text.
    LOG_FORMAT: Literal["text", "json"] = "text"

    # Windows installs tesseract outside PATH, so the host .env points at the .exe. Unset,
    # pytesseract finds `tesseract` on PATH; the Docker image sets /usr/bin/tesseract anyway.
    TESSERACT_PATH: str | None = None

    # Postgres only since Day 15 (document_chunks needs pgvector and full-text search), so there is
    # no default: a missing URL fails startup instead of silently opening some local file.
    # A Postgres URL carries the role's password, so it is a secret like the API keys.
    DATABASE_URL: SecretStr
    # The schema the Postgres role's search_path must resolve to (rag, rag_staging). Models are
    # schema-agnostic; this only lets Alembic and the app refuse a role whose search_path was lost,
    # which would otherwise create every table in `public`.
    DATABASE_SCHEMA: str

    # Where uploaded files live (Day 15). "local": the uploads/ directory under the backend's working
    # directory (dev, tests, Docker volume). "supabase": a private Supabase Storage bucket over its S3
    # API (Render: its disk is wiped on every restart). S3 access keys reach Storage only, not the
    # database or Auth (Decision 5B).
    STORAGE_BACKEND: Literal["local", "supabase"] = "local"
    STORAGE_BUCKET: str | None = None
    SUPABASE_S3_ENDPOINT: str | None = None
    SUPABASE_S3_REGION: str | None = None
    SUPABASE_S3_ACCESS_KEY_ID: str | None = None
    SUPABASE_S3_SECRET_ACCESS_KEY: SecretStr | None = None

    @model_validator(mode="after")
    def _check_storage_settings(self) -> "Settings":
        if self.STORAGE_BACKEND != "supabase":
            return self
        missing = [
            name
            for name in (
                "STORAGE_BUCKET", "SUPABASE_S3_ENDPOINT", "SUPABASE_S3_REGION",
                "SUPABASE_S3_ACCESS_KEY_ID", "SUPABASE_S3_SECRET_ACCESS_KEY",
            )
            if not getattr(self, name)
        ]
        if missing:
            raise ValueError(f"STORAGE_BACKEND=supabase also needs: {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _check_database_settings(self) -> "Settings":
        # Messages never echo the URL: it may hold a password.
        scheme = self.database_scheme
        if scheme in ("postgres", "postgresql") or (scheme.startswith("postgresql+") and scheme != POSTGRES_SCHEME):
            raise ValueError(
                f"DATABASE_URL must start with {POSTGRES_SCHEME}:// (the installed psycopg 3 driver); "
                f"got {scheme}://. Replace the prefix of the URL Supabase gives you."
            )
        if scheme != POSTGRES_SCHEME:
            raise ValueError(f"DATABASE_URL must be a {POSTGRES_SCHEME}:// URL; got {scheme}://")
        return self

    @model_validator(mode="after")
    def _check_origin_regex(self) -> "Settings":
        pattern = self.ALLOWED_ORIGIN_REGEX
        if not pattern:
            return self
        # Starlette full-matches anyway; requiring the anchors keeps the intent readable in the
        # setting itself, and a pattern copied into another tool stays anchored.
        if not (pattern.startswith("^") and pattern.endswith("$")):
            raise ValueError("ALLOWED_ORIGIN_REGEX must start with ^ and end with $")
        try:
            compiled = re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"ALLOWED_ORIGIN_REGEX is not a valid regular expression: {exc}") from exc
        if compiled.fullmatch(UNRELATED_ORIGIN_PROBE):
            raise ValueError(f"ALLOWED_ORIGIN_REGEX is too broad: it matches {UNRELATED_ORIGIN_PROBE}")
        return self

    @model_validator(mode="after")
    def _check_langfuse_settings(self) -> "Settings":
        has_public = bool(self.LANGFUSE_PUBLIC_KEY)
        has_secret = bool(self.LANGFUSE_SECRET_KEY.get_secret_value())
        # One key alone is a half-finished setup: tracing would silently stay off (or every export
        # would fail with 401), and nobody would notice until a trace was needed.
        if has_public != has_secret:
            raise ValueError("LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must be set together (or neither)")
        if not LANGFUSE_ENVIRONMENT_PATTERN.fullmatch(self.LANGFUSE_ENVIRONMENT):
            raise ValueError(
                "LANGFUSE_ENVIRONMENT must be 1-40 characters of a-z, 0-9, '-' or '_', not starting with 'langfuse'"
            )
        if not LANGFUSE_PROMPT_LABEL_PATTERN.fullmatch(self.LANGFUSE_PROMPT_LABEL):
            raise ValueError("LANGFUSE_PROMPT_LABEL must be a Langfuse label: a-z, 0-9, '-', '_' or '.'")
        host = self.LANGFUSE_HOST
        # The secret key travels in every export's Authorization header: never over plain HTTP,
        # except to a self-hosted Langfuse on this machine.
        if not (host.startswith("https://") or host.startswith(("http://localhost", "http://127.0.0.1"))):
            raise ValueError("LANGFUSE_HOST must be an https:// URL (http:// only for localhost)")
        return self

    @property
    def tracing_enabled(self) -> bool:
        return bool(self.LANGFUSE_PUBLIC_KEY)

    @property
    def database_scheme(self) -> str:
        return self.DATABASE_URL.get_secret_value().split("://", 1)[0].lower()

    @property
    def redis_url(self) -> str:
        """Query and web caches. Set-but-empty stays empty, as os.getenv(name, default) did."""
        return DEFAULT_REDIS_URL if self.REDIS_URL is None else self.REDIS_URL

    @property
    def semantic_cache_redis_url(self) -> str:
        # A dedicated setting lets the semantic cache live in its own Redis DB, so flushing the
        # query/web caches in REDIS_URL's DB doesn't wipe it. Falling back to REDIS_URL keeps
        # deployments that set only REDIS_URL (Render today) on their current DB.
        return self.SEMANTIC_CACHE_REDIS_URL or self.REDIS_URL or DEFAULT_SEMANTIC_CACHE_REDIS_URL

    @property
    def allowed_origins(self) -> list[str]:
        # Explicit allowlist: with "*" and credentials, Starlette echoes back any Origin that
        # sends a cookie (G4). Stripped, because "https://x.app " would never match an Origin.
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]

    @property
    def allowed_origin_regex(self) -> str | None:
        return self.ALLOWED_ORIGIN_REGEX or None


settings = Settings()
