"""Context added to chunks before indexing, so search can find a chunk whose own text lacks the
words of the question. Search uses the context; answers and citations use the chunk text.

Two kinds:
- headings: the section path from the document structure, at no cost;
- LLM-written: the method from Anthropic's "Contextual Retrieval" (2024), one call per chunk with
  the whole document, cached on disk. The document is the first message, on its own, so the
  provider's prompt cache can reuse it across chunks.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable

from expense_compliance.retrieval.chunking import Chunk, Policy

# Anthropic's prompt, split in two messages. The prompt cache only reused a prefix that ended at
# a message boundary: with document and chunk in one message, no call was served from cache.
DOCUMENT_PROMPT = """<document>
{document}
</document>"""
CONTEXT_PROMPT = """Here is the chunk we want to situate within the whole document
<chunk>
{chunk}
</chunk>
Please give a short succinct context to situate this chunk within the overall document for the \
purposes of improving search retrieval of the chunk. Answer only with the succinct context and \
nothing else."""


def with_context(chunks: list[Chunk], make_context: Callable[[Chunk], str]) -> list[Chunk]:
    return [replace(c, context=make_context(c)) for c in chunks]


def heading_context(policy: Policy, chunk: Chunk) -> str:
    """For example "Section 3 Meals > 3.1 Meal limits"."""
    paths = []
    for section_id in chunk.section_ids:
        top = section_id.split(".")[0]
        path = f"Section {top} {policy.sections[top].title}"
        if section_id != top:
            title = policy.sections[section_id].title
            # Untitled subsections take their parent's title; don't repeat it.
            path += f" > {section_id}" + (
                "" if title == policy.sections[top].title else f" {title}"
            )
        paths.append(path)
    return "; ".join(paths)


class ContextWriter:
    """Writes the LLM context for a chunk. Cached by model, document and chunk text."""

    def __init__(
        self,
        llm: Runnable[LanguageModelInput, BaseMessage],
        model: str,
        document: str,
        path: Path,
    ) -> None:
        self.llm = llm
        self.model = model
        self.document = document
        self.path = path
        self.cache: dict[str, str] = json.loads(path.read_text()) if path.exists() else {}
        self.calls = 0
        self.input_tokens = 0
        self.cached_tokens = 0

    def __call__(self, chunk: Chunk) -> str:
        key = hashlib.sha256(f"{self.model}\n{self.document}\n{chunk.text}".encode()).hexdigest()
        if key not in self.cache:
            reply = self.llm.invoke(
                [
                    SystemMessage(DOCUMENT_PROMPT.format(document=self.document)),
                    HumanMessage(CONTEXT_PROMPT.format(chunk=chunk.text)),
                ]
            )
            self.calls += 1
            usage = getattr(reply, "usage_metadata", None) or {}
            self.input_tokens += usage.get("input_tokens", 0)
            details = usage.get("input_token_details") or {}
            self.cached_tokens += details.get("cache_read") or 0  # May be None.
            self.cache[key] = reply.text.strip()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.cache, indent=1))
        return self.cache[key]
