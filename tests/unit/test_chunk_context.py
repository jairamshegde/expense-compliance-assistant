from dataclasses import replace
from pathlib import Path
from typing import Any

from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from expense_compliance.retrieval.chunking import Chunk, load_policy, section_chunks
from expense_compliance.retrieval.context import ContextWriter, heading_context, with_context
from expense_compliance.retrieval.search import Index

POLICY = load_policy()
CHUNKS = {c.section_ids[0]: c for c in section_chunks(POLICY)}


def test_heading_context_names_the_section_path() -> None:
    assert heading_context(POLICY, CHUNKS["3.1"]) == "Section 3 Meals > 3.1 Meal limits"
    assert heading_context(POLICY, CHUNKS["11"]) == "Section 11 Non-reimbursable expenses"
    assert heading_context(POLICY, CHUNKS["1.1"]) == "Section 1 Purpose and scope > 1.1"


def test_heading_context_lists_every_section_of_a_chunk() -> None:
    chunk = Chunk("text", ("6.4", "7.1"), "3.2")

    assert heading_context(POLICY, chunk) == (
        "Section 6 Lodging > 6.4; Section 7 Office supplies and equipment > 7.1"
    )


def test_search_text_puts_the_context_first_and_keeps_the_text() -> None:
    [chunk] = with_context([CHUNKS["3.1"]], lambda c: "About meals.")

    assert chunk.text == CHUNKS["3.1"].text
    assert chunk.search_text == f"About meals.\n\n{CHUNKS['3.1'].text}"
    assert CHUNKS["3.1"].search_text == CHUNKS["3.1"].text  # no context, no change


def test_the_index_searches_the_context() -> None:
    plain = CHUNKS["3.1"]
    tagged = replace(CHUNKS["6.3"], context="zebra")
    index = Index([plain, tagged], DeterministicFakeEmbedding(size=8))

    [hit] = index.search("zebra", method="bm25", k=1)

    assert hit.chunk == tagged


class FakeLLM:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.messages: list[Any] = []

    def __call__(self, messages: Any) -> AIMessage:
        self.messages.append(messages)
        self.prompts.append(messages[-1].text)
        return AIMessage(
            f" context {len(self.prompts)} ",
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 5,
                "total_tokens": 105,
                "input_token_details": {"cache_read": 60},
            },
        )


def test_context_writer_sends_the_document_as_its_own_first_message(tmp_path: Path) -> None:
    # The prompt cache only reused a prefix that ended at a message boundary, so the document
    # is a message of its own and the chunk follows in a second one.
    llm = FakeLLM()
    writer = ContextWriter(RunnableLambda(llm), "m", "THE DOCUMENT", tmp_path / "c.json")

    assert writer(CHUNKS["6.3"]) == "context 1"
    document, chunk = llm.messages[0]
    assert "THE DOCUMENT" in document.text
    assert CHUNKS["6.3"].text not in document.text
    assert CHUNKS["6.3"].text in chunk.text
    assert (writer.calls, writer.input_tokens, writer.cached_tokens) == (1, 100, 60)


def test_context_writer_caches_by_model_document_and_chunk(tmp_path: Path) -> None:
    llm = FakeLLM()
    path = tmp_path / "c.json"

    ContextWriter(RunnableLambda(llm), "m", "doc", path)(CHUNKS["6.3"])
    again = ContextWriter(RunnableLambda(llm), "m", "doc", path)
    assert again(CHUNKS["6.3"]) == "context 1"
    assert again.calls == 0

    ContextWriter(RunnableLambda(llm), "m", "doc v2", path)(CHUNKS["6.3"])
    ContextWriter(RunnableLambda(llm), "other", "doc", path)(CHUNKS["6.3"])
    assert len(llm.prompts) == 3
