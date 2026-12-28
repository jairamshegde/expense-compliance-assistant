from pathlib import Path

import pytest

from expense_compliance.core.config import ROOT, get_settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("expense_compliance.core.config.load_dotenv", lambda: None)
    for name in (
        "LLM_PROVIDER",
        "MODEL",
        "REASONING_EFFORT",
        "OPENAI_API_KEY",
        "DEEPSEEK_API_KEY",
        "CURRENT_EMPLOYEE_ID",
        "EXPENSES_FILE",
        "PHOENIX_COLLECTOR_ENDPOINT",
        "ARIZE_SPACE_ID",
        "ARIZE_API_KEY",
        "EMBEDDING_MODEL",
        "EMBEDDINGS_CACHE",
        "CHUNK_CONTEXT_CACHE",
        "CHUNK_CONTEXT",
        "RETRIEVAL_METHOD",
        "RERANK",
        "POLICY_CONTEXT",
        "POLICY_MIN_RELEVANCE",
        "DATABASE_URL",
        "JWT_SECRET",
        "LLM_PROVIDER_DEMO",
        "MODEL_DEMO",
        "API_KEY_DEMO",
        "LLM_PROVIDER_PRESENTER",
        "MODEL_PRESENTER",
        "API_KEY_PRESENTER",
        "FALLBACK_PROVIDER_PRESENTER",
        "FALLBACK_MODEL_PRESENTER",
        "FALLBACK_API_KEY_PRESENTER",
        "TRUSTED_PROXY_HOPS",
        "API_DOCS",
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
    assert settings.policy_context == "stuffing"
    assert settings.policy_min_relevance is None


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1002")
    monkeypatch.setenv("EXPENSES_FILE", str(tmp_path / "x.json"))
    monkeypatch.setenv("PHOENIX_COLLECTOR_ENDPOINT", "http://localhost:6006/v1/traces")

    settings = get_settings()

    assert settings.phoenix_endpoint == "http://localhost:6006/v1/traces"

    assert settings.current_employee_id == "E1002"
    assert settings.expenses_file == tmp_path / "x.json"


def test_arize_keys_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    monkeypatch.setenv("ARIZE_SPACE_ID", "space")
    monkeypatch.setenv("ARIZE_API_KEY", "key")

    settings = get_settings()

    assert (settings.arize_space_id, settings.arize_api_key) == ("space", "key")


@pytest.mark.parametrize("name", ["ARIZE_SPACE_ID", "ARIZE_API_KEY"])
def test_one_arize_key_alone_fails(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    monkeypatch.setenv(name, "value")

    with pytest.raises(RuntimeError, match="ARIZE_SPACE_ID and ARIZE_API_KEY"):
        get_settings()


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


def test_policy_choices_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    monkeypatch.setenv("POLICY_CONTEXT", "retrieval")
    monkeypatch.setenv("POLICY_MIN_RELEVANCE", "0.3")

    settings = get_settings()

    assert settings.policy_context == "retrieval"
    assert settings.policy_min_relevance == 0.3


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("POLICY_CONTEXT", "everything"),
        ("POLICY_MIN_RELEVANCE", "high"),
        ("POLICY_MIN_RELEVANCE", "1.5"),
    ],
)
def test_bad_policy_choices_fail(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    monkeypatch.setenv(name, value)

    with pytest.raises(RuntimeError, match=name):
        get_settings()


def test_root_is_the_repository() -> None:
    assert (ROOT / "pyproject.toml").exists()
    assert (ROOT / "data" / "seed" / "team_expenses.json").exists()


def test_database_url_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    assert get_settings().database_url is None

    url = "postgresql://expense:expense@localhost:5432/expense"
    monkeypatch.setenv("DATABASE_URL", url)
    assert get_settings().database_url == url


def test_jwt_secret_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    assert get_settings().jwt_secret is None

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    assert get_settings().jwt_secret == "x" * 32


def test_tier_models_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    monkeypatch.setenv("MODEL_DEMO", "gpt-demo")
    monkeypatch.setenv("API_KEY_DEMO", "sk-demo")
    monkeypatch.setenv("LLM_PROVIDER_PRESENTER", "deepseek")
    monkeypatch.setenv("MODEL_PRESENTER", "deepseek-pro")

    settings = get_settings()

    assert settings.tier_models == {
        "demo": ("openai", "gpt-demo", "sk-demo"),
        "presenter": ("deepseek", "deepseek-pro", None),
    }


FALLBACK = {
    "FALLBACK_PROVIDER_PRESENTER": "deepseek",
    "FALLBACK_MODEL_PRESENTER": "deepseek-pro",
    "FALLBACK_API_KEY_PRESENTER": "ds-key",
}


def test_presenter_fallback_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    for name, value in FALLBACK.items():
        monkeypatch.setenv(name, value)

    assert get_settings().presenter_fallback == ("deepseek", "deepseek-pro", "ds-key")


def test_presenter_fallback_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")

    assert get_settings().presenter_fallback is None


@pytest.mark.parametrize("unset", list(FALLBACK))
def test_partial_presenter_fallback_fails(monkeypatch: pytest.MonkeyPatch, unset: str) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    for name, value in FALLBACK.items():
        if name != unset:
            monkeypatch.setenv(name, value)

    with pytest.raises(
        RuntimeError,
        match="Set all of FALLBACK_PROVIDER_PRESENTER, FALLBACK_MODEL_PRESENTER and "
        "FALLBACK_API_KEY_PRESENTER, or none.",
    ):
        get_settings()


def test_unknown_fallback_provider_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    for name, value in FALLBACK.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("FALLBACK_PROVIDER_PRESENTER", "gemini")

    with pytest.raises(RuntimeError, match="FALLBACK_PROVIDER_PRESENTER must be one of"):
        get_settings()


def test_trusted_proxy_hops_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    assert get_settings().trusted_proxy_hops == 0

    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert get_settings().trusted_proxy_hops == 1


@pytest.mark.parametrize("value", ["-1", "x"])
def test_bad_trusted_proxy_hops_fail(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", value)

    with pytest.raises(RuntimeError, match="TRUSTED_PROXY_HOPS"):
        get_settings()


def test_api_docs_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1001")
    assert get_settings().api_docs is True

    monkeypatch.setenv("API_DOCS", "false")
    assert get_settings().api_docs is False
