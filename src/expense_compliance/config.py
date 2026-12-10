"""Settings, read from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    model: str | None
    reasoning_effort: str
    openai_api_key: str | None
    deepseek_api_key: str | None
    current_employee_id: str
    expenses_file: Path
    phoenix_endpoint: str | None = None  # Tracing is off when unset.
    embedding_model: str = "text-embedding-3-small"
    embeddings_cache: Path = ROOT / "var" / "embeddings.json"
    context_cache: Path = ROOT / "var" / "chunk_contexts.json"


def get_settings() -> Settings:
    load_dotenv()
    employee_id = os.getenv("CURRENT_EMPLOYEE_ID")
    if not employee_id:
        # No fallback identity: a missing value must stop the run, not act as someone.
        raise RuntimeError("Set CURRENT_EMPLOYEE_ID in .env, for example E1001.")
    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER") or "openai",
        model=os.getenv("MODEL") or None,
        reasoning_effort=os.getenv("REASONING_EFFORT") or "medium",
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        deepseek_api_key=os.getenv("DEEPSEEK_API_KEY") or None,
        current_employee_id=employee_id,
        expenses_file=Path(os.getenv("EXPENSES_FILE") or ROOT / "var" / "expenses.json"),
        phoenix_endpoint=os.getenv("PHOENIX_COLLECTOR_ENDPOINT") or None,
        embedding_model=os.getenv("EMBEDDING_MODEL") or "text-embedding-3-small",
        embeddings_cache=Path(os.getenv("EMBEDDINGS_CACHE") or ROOT / "var" / "embeddings.json"),
        context_cache=Path(
            os.getenv("CHUNK_CONTEXT_CACHE") or ROOT / "var" / "chunk_contexts.json"
        ),
    )
