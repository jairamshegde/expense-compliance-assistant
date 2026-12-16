"""Build the policy agent from settings: POLICY_CONTEXT picks stuffing or retrieval."""

from langchain_core.language_models import BaseChatModel

from expense_compliance.agents.policy.workflow import PolicyAgent, PolicyAnswer, Retrieval, stuffing
from expense_compliance.core.config import Settings
from expense_compliance.core.llm import make_embeddings, make_openai_client
from expense_compliance.retrieval.chunking import POLICY_FILE, parse_policy
from expense_compliance.retrieval.policy_index import build_policy_index
from expense_compliance.retrieval.rerank import DecisionsReranker


def build_policy_agent(settings: Settings, llm: BaseChatModel) -> PolicyAgent:
    """`llm` answers, and with retrieval also rewrites follow-ups and writes chunk contexts.
    It must support structured output; for DeepSeek that means thinking off."""
    document = POLICY_FILE.read_text()
    policy = parse_policy(document)
    if settings.policy_context == "stuffing":
        context = stuffing(document, policy)
    else:
        if settings.policy_min_relevance is not None and not settings.rerank:
            raise RuntimeError("POLICY_MIN_RELEVANCE is a re-rank probability; set RERANK=true.")
        index = build_policy_index(settings, llm, make_embeddings(settings))
        reranker = DecisionsReranker(make_openai_client(settings)) if settings.rerank else None
        context = Retrieval(index, llm, settings.retrieval_method, reranker)
    model = llm.with_structured_output(PolicyAnswer)
    return PolicyAgent(model, policy, context, settings.policy_min_relevance)
