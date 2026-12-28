"""Settings, read from environment variables."""

import os
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = ROOT / "data"

# Retrieval choices, measured in the retrieval eval. See docs/adr/0003-retrieval-design.md.
CHUNK_CONTEXTS = ("llm", "heading", "none")
RETRIEVAL_METHODS = ("vector", "hybrid", "bm25")
# How the policy agent selects context. Stuffing is the baseline that retrieval must beat (M1.5).
POLICY_CONTEXTS = ("stuffing", "retrieval")
# The employees the presenter account can act as; it starts as the first.
PRESENTER_EMPLOYEES = ("E1002", "E1003")
# How long a login lasts, per tier.
TOKEN_LIFETIME: dict[str, timedelta] = {"demo": timedelta(hours=1), "presenter": timedelta(hours=8)}
TIERS = ("demo", "presenter")
# Which of a tier's models a session uses. Only the presenter can have a fallback.
Provider = Literal["primary", "fallback"]
_FALLBACK_PROVIDERS = ("openai", "deepseek")
_FALLBACK_VARS = (
    "FALLBACK_PROVIDER_PRESENTER",
    "FALLBACK_MODEL_PRESENTER",
    "FALLBACK_API_KEY_PRESENTER",
)


def graph_key(tier: str, provider: str) -> str:
    """The key of a tier's graph in `app.state.graphs`: the tier for its primary model."""
    return tier if provider == "primary" else f"{tier}:fallback"


@dataclass(frozen=True)
class TierLimits:
    """What one tier's model may spend. `None` means no limit."""

    reasoning_effort: str
    max_output_tokens: int  # Per reply.
    turns_per_session: int | None
    logins_per_ip_per_day: int | None
    tokens_per_day: int  # All sessions of the account, input plus output.
    step_limit: int  # Graph steps per run.


TIER_LIMITS: dict[str, TierLimits] = {
    "demo": TierLimits("low", 800, 7, 3, 500_000, 15),
    "presenter": TierLimits("high", 4000, None, None, 2_000_000, 40),
}
_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    model: str | None
    reasoning_effort: str
    openai_api_key: str | None
    deepseek_api_key: str | None
    current_employee_id: str
    expenses_file: Path
    # Tracing goes to Arize AX with both keys, else to the Phoenix endpoint, else it is off.
    phoenix_endpoint: str | None = None
    arize_space_id: str | None = None
    arize_api_key: str | None = None
    embedding_model: str = "text-embedding-3-small"
    embeddings_cache: Path = ROOT / "var" / "embeddings.json"
    context_cache: Path = ROOT / "var" / "chunk_contexts.json"
    chunk_context: str = "llm"
    retrieval_method: str = "vector"
    rerank: bool = True
    policy_context: str = "stuffing"
    policy_min_relevance: float | None = None  # Re-rank probability; no check when unset.
    database_url: str | None = None  # Postgres; the web API needs it, the terminal client not.
    jwt_secret: str | None = None  # Signs login tokens; the web API needs it.
    max_output_tokens: int | None = None  # Per reply; no cap when unset.
    # The web API's model per tier: {tier: (provider, model, api_key)}.
    tier_models: dict[str, tuple[str, str | None, str | None]] = field(default_factory=dict)
    # The presenter's optional second model: (provider, model, api_key). None when unset.
    presenter_fallback: tuple[str, str, str] | None = None
    # Proxies in front of the API that append to X-Forwarded-For: 0 locally, 3 on Render
    # (Cloudflare and the proxies behind it).
    trusted_proxy_hops: int = 0
    api_docs: bool = True  # /docs, /redoc and /openapi.json; off in production.


def get_settings() -> Settings:
    load_dotenv()
    employee_id = os.getenv("CURRENT_EMPLOYEE_ID")
    if not employee_id:
        # No fallback identity: a missing value must stop the run, not act as someone.
        raise RuntimeError("Set CURRENT_EMPLOYEE_ID in .env, for example E1001.")
    arize_space_id = os.getenv("ARIZE_SPACE_ID") or None
    arize_api_key = os.getenv("ARIZE_API_KEY") or None
    if bool(arize_space_id) != bool(arize_api_key):
        raise RuntimeError("Set both ARIZE_SPACE_ID and ARIZE_API_KEY, or neither.")
    chunk_context = _choice("CHUNK_CONTEXT", "llm", CHUNK_CONTEXTS)
    retrieval_method = _choice("RETRIEVAL_METHOD", "vector", RETRIEVAL_METHODS)
    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER") or "openai",
        model=os.getenv("MODEL") or None,
        reasoning_effort=os.getenv("REASONING_EFFORT") or "medium",
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        deepseek_api_key=os.getenv("DEEPSEEK_API_KEY") or None,
        current_employee_id=employee_id,
        expenses_file=Path(os.getenv("EXPENSES_FILE") or ROOT / "var" / "expenses.json"),
        phoenix_endpoint=os.getenv("PHOENIX_COLLECTOR_ENDPOINT") or None,
        arize_space_id=arize_space_id,
        arize_api_key=arize_api_key,
        embedding_model=os.getenv("EMBEDDING_MODEL") or "text-embedding-3-small",
        embeddings_cache=Path(os.getenv("EMBEDDINGS_CACHE") or ROOT / "var" / "embeddings.json"),
        chunk_context=chunk_context,
        retrieval_method=retrieval_method,
        rerank=_flag("RERANK", default=True),
        policy_context=_choice("POLICY_CONTEXT", "stuffing", POLICY_CONTEXTS),
        policy_min_relevance=_probability("POLICY_MIN_RELEVANCE"),
        context_cache=Path(
            os.getenv("CHUNK_CONTEXT_CACHE") or ROOT / "var" / "chunk_contexts.json"
        ),
        database_url=os.getenv("DATABASE_URL") or None,
        jwt_secret=os.getenv("JWT_SECRET") or None,
        tier_models={tier: _tier_model(tier) for tier in TIERS},
        presenter_fallback=_presenter_fallback(),
        trusted_proxy_hops=_count("TRUSTED_PROXY_HOPS"),
        api_docs=_flag("API_DOCS", default=True),
    )


def _presenter_fallback() -> tuple[str, str, str] | None:
    values = [os.getenv(name) or None for name in _FALLBACK_VARS]
    if not any(values):
        return None
    if not all(values):
        raise RuntimeError(
            "Set all of FALLBACK_PROVIDER_PRESENTER, FALLBACK_MODEL_PRESENTER and "
            "FALLBACK_API_KEY_PRESENTER, or none."
        )
    provider = _choice("FALLBACK_PROVIDER_PRESENTER", "", _FALLBACK_PROVIDERS)
    return provider, str(values[1]), str(values[2])


def _tier_model(tier: str) -> tuple[str, str | None, str | None]:
    suffix = tier.upper()
    return (
        os.getenv(f"LLM_PROVIDER_{suffix}") or "openai",
        os.getenv(f"MODEL_{suffix}") or None,
        os.getenv(f"API_KEY_{suffix}") or None,
    )


def _choice(name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = (os.getenv(name) or default).lower()
    if value not in allowed:
        raise RuntimeError(f"{name} must be one of: {', '.join(allowed)}. Got {value!r}.")
    return value


def _count(name: str) -> int:
    value = os.getenv(name) or "0"
    if not value.isdigit():
        raise RuntimeError(f"{name} must be a whole number, 0 or more. Got {value!r}.")
    return int(value)


def _flag(name: str, default: bool) -> bool:
    value = (os.getenv(name) or "").lower()
    if not value:
        return default
    if value in _TRUE | _FALSE:
        return value in _TRUE
    raise RuntimeError(f"{name} must be true or false. Got {value!r}.")


def _probability(name: str) -> float | None:
    value = os.getenv(name)
    if not value:
        return None
    try:
        number = float(value)
    except ValueError:
        number = -1.0
    if not 0 <= number <= 1:
        raise RuntimeError(f"{name} must be a number from 0 to 1. Got {value!r}.")
    return number
