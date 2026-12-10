from pathlib import Path

import pytest

from expense_compliance.config import ROOT, get_settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("expense_compliance.config.load_dotenv", lambda: None)
    for name in (
        "LLM_PROVIDER",
        "MODEL",
        "REASONING_EFFORT",
        "OPENAI_API_KEY",
        "DEEPSEEK_API_KEY",
        "CURRENT_EMPLOYEE_ID",
        "EXPENSES_FILE",
        "PHOENIX_COLLECTOR_ENDPOINT",
        "EMBEDDING_MODEL",
        "EMBEDDINGS_CACHE",
        "CHUNK_CONTEXT_CACHE",
        "CHUNK_CONTEXT",
        "RETRIEVAL_METHOD",
        "RERANK",
    ):
        monkeypatch.delenv(name, raising=False)


def test_missing_employee_id_fails_instead_of_defaulting() -> None:
    with pytest.raises(RuntimeError, match="CURRENT_EMPLOYEE_ID"):
        get_settings()


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")

    settings = get_settings()

    assert settings.llm_provider == "openai"
    assert settings.reasoning_effort == "medium"
    assert settings.openai_api_key is None
    assert settings.deepseek_api_key is None
    assert settings.current_employee_id == "E1001"
    assert settings.expenses_file == ROOT / "var" / "expenses.json"
    assert settings.phoenix_endpoint is None
    assert settings.embedding_model == "text-embedding-3-small"
    assert settings.embeddings_cache == ROOT / "var" / "embeddings.json"
    assert settings.context_cache == ROOT / "var" / "chunk_contexts.json"
    assert settings.chunk_context == "llm"
    assert settings.retrieval_method == "vector"
    assert settings.rerank is True


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1002")
    monkeypatch.setenv("EXPENSES_FILE", str(tmp_path / "x.json"))
    monkeypatch.setenv("PHOENIX_COLLECTOR_ENDPOINT", "http://localhost:6006/v1/traces")

    settings = get_settings()

    assert settings.phoenix_endpoint == "http://localhost:6006/v1/traces"

    assert settings.current_employee_id == "E1002"
    assert settings.expenses_file == tmp_path / "x.json"


def test_retrieval_choices_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    monkeypatch.setenv("CHUNK_CONTEXT", "heading")
    monkeypatch.setenv("RETRIEVAL_METHOD", "hybrid")
    monkeypatch.setenv("RERANK", "false")

    settings = get_settings()

    assert settings.chunk_context == "heading"
    assert settings.retrieval_method == "hybrid"
    assert settings.rerank is False


@pytest.mark.parametrize(
    ("name", "value"),
    [("CHUNK_CONTEXT", "summary"), ("RETRIEVAL_METHOD", "faiss"), ("RERANK", "maybe")],
)
def test_unknown_retrieval_choices_fail(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    monkeypatch.setenv(name, value)

    with pytest.raises(RuntimeError, match=name):
        get_settings()
