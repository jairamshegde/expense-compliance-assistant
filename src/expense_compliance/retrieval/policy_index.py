"""Build the policy search index from settings: section chunks, the chosen context, cached
embeddings. See docs/adr/0003-retrieval-design.md."""

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import BaseMessage
from langchain_core.runnables import Runnable

from expense_compliance.core.config import Settings
from expense_compliance.retrieval.chunking import POLICY_FILE, parse_policy, section_chunks
from expense_compliance.retrieval.context import ContextWriter, heading_context, with_context
from expense_compliance.retrieval.embeddings import CachedEmbeddings
from expense_compliance.retrieval.search import Index


def build_policy_index(
    settings: Settings,
    context_llm: Runnable[LanguageModelInput, BaseMessage] | None,
    embeddings: Embeddings,
) -> Index:
    """`context_llm` writes chunk contexts when CHUNK_CONTEXT is llm. Contexts and embeddings are
    cached on disk, so a rebuild with an unchanged policy makes no API calls for them."""
    text = POLICY_FILE.read_text()
    policy = parse_policy(text)
    chunks = section_chunks(policy)
    if settings.chunk_context == "heading":
        chunks = with_context(chunks, lambda c: heading_context(policy, c))
    elif settings.chunk_context == "llm":
        if context_llm is None:
            raise ValueError("CHUNK_CONTEXT=llm needs a model to write chunk contexts.")
        writer = ContextWriter(context_llm, settings.model or "", text, settings.context_cache)
        chunks = with_context(chunks, writer)
    cached = CachedEmbeddings(embeddings, settings.embedding_model, settings.embeddings_cache)
    return Index(chunks, cached)
