"""Parse the policy document into sections, and cut it into chunks for retrieval.

Two strategies: one chunk per section, or fixed-size chunks with overlap. Sizes are counted in
`cl100k_base` tokens, the tokenizer of OpenAI's embedding models. Chunks are built from whole
blocks (paragraphs, lists, tables), so a table is never split.

    python -m expense_compliance.retrieval.chunking    prints chunk sizes for both strategies
"""

import re
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache

import tiktoken

from expense_compliance.core.config import DATA_DIR

POLICY_FILE = DATA_DIR / "policy" / "expense_policy.md"
ENCODING = "cl100k_base"
MAX_TOKENS = 128
OVERLAP_TOKENS = 32

TokenCounter = Callable[[str], int]

_VERSION = re.compile(r"\*\*Version (\d+(?:\.\d+)*)")
_SECTION = re.compile(r"^## (\d+)\. (.+)$")
_SUBSECTION = re.compile(r"^(\d+\.\d+) ")
_SUBSECTION_TITLE = re.compile(r"^\d+\.\d+ \*\*(.+?)[.:]?\*\*")


@dataclass(frozen=True)
class Section:
    section_id: str
    title: str
    version: str
    blocks: tuple[str, ...]

    @property
    def text(self) -> str:
        return "\n\n".join(self.blocks)


@dataclass(frozen=True)
class Policy:
    version: str
    leaves: list[Section]  # The smallest sections, in document order. Chunks are built from these.
    sections: dict[str, Section]  # Leaves and their parent sections, by id. Citations use these.


@dataclass(frozen=True)
class Chunk:
    text: str  # What answers quote and citations show.
    section_ids: tuple[str, ...]
    version: str
    context: str = ""  # Added for search only; see retrieval/context.py.

    @property
    def search_text(self) -> str:
        return f"{self.context}\n\n{self.text}" if self.context else self.text


@cache
def _encoding() -> tiktoken.Encoding:
    # Downloads the encoding on first use, then reads it from tiktoken's cache.
    return tiktoken.get_encoding(ENCODING)


def count_tokens(text: str) -> int:
    return len(_encoding().encode(text))


def parse_policy(text: str) -> Policy:
    """Split the document into numbered sections. A section with no subsections is a leaf."""
    match = _VERSION.search(text)
    if not match:
        raise ValueError("The policy has no version line.")
    version = match.group(1)

    leaves: list[Section] = []
    parents: list[Section] = []
    heading: tuple[str, str, str] | None = None  # (id, title, heading block)
    children: list[Section] = []
    intro: list[str] = []  # Blocks after a heading and before its first subsection.
    current: tuple[str, str, list[str]] | None = None  # (id, title, blocks)

    def close_subsection() -> None:
        nonlocal current
        if current:
            section = Section(current[0], current[1], version, tuple(current[2]))
            children.append(section)
            leaves.append(section)
        current = None

    def close_section() -> None:
        nonlocal heading, children, intro
        close_subsection()
        if heading:
            section_id, title, block = heading
            if children:
                blocks = (block, *(b for c in children for b in c.blocks))
                parents.append(Section(section_id, title, version, blocks))
            else:
                leaves.append(Section(section_id, title, version, (block, *intro)))
        heading, children, intro = None, [], []

    for block in (b.strip() for b in re.split(r"\n\s*\n", text)):
        if not block:
            continue
        if section := _SECTION.match(block):
            close_section()
            heading = (section.group(1), section.group(2).strip(), block)
        elif heading is None:
            continue  # Title, version line and rule above the first section.
        elif sub := _SUBSECTION.match(block):
            close_subsection()
            titled = _SUBSECTION_TITLE.match(block)
            title = titled.group(1) if titled else heading[1]
            current = (sub.group(1), title, [*intro, block])
            intro = []
        elif current:
            current[2].append(block)
        else:
            intro.append(block)
    close_section()

    sections = {s.section_id: s for s in [*leaves, *parents]}
    return Policy(version=version, leaves=leaves, sections=sections)


def load_policy() -> Policy:
    return parse_policy(POLICY_FILE.read_text())


def section_chunks(policy: Policy) -> list[Chunk]:
    return [Chunk(s.text, (s.section_id,), s.version) for s in policy.leaves]


def fixed_size_chunks(
    policy: Policy,
    max_tokens: int = MAX_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
    count_tokens: TokenCounter = count_tokens,
) -> list[Chunk]:
    """Windows of whole blocks, each at most `max_tokens` unless one block is bigger.

    Each window starts with the previous window's last blocks, up to `overlap_tokens`.
    """
    if not 0 <= overlap_tokens < max_tokens:
        raise ValueError("overlap_tokens must be at least 0 and less than max_tokens.")
    items = [(block, leaf.section_id) for leaf in policy.leaves for block in leaf.blocks]

    def size(start: int, end: int) -> int:
        return count_tokens("\n\n".join(block for block, _ in items[start:end]))

    chunks = []
    start = 0
    while True:
        end = start + 1
        while end < len(items) and size(start, end + 1) <= max_tokens:
            end += 1
        chunks.append(_chunk(items[start:end], policy.version))
        if end == len(items):
            return chunks
        next_start = end
        # Step back over whole blocks for the overlap, always moving forward overall.
        while next_start - 1 > start and size(next_start - 1, end) <= overlap_tokens:
            next_start -= 1
        start = next_start


def _chunk(items: Sequence[tuple[str, str]], version: str) -> Chunk:
    section_ids = tuple(dict.fromkeys(section_id for _, section_id in items))
    return Chunk("\n\n".join(block for block, _ in items), section_ids, version)


def _sizes(chunks: list[Chunk]) -> str:
    tokens = [count_tokens(c.text) for c in chunks]
    return (
        f"{len(chunks)} chunks, tokens min {min(tokens)}, "
        f"median {statistics.median(tokens):g}, max {max(tokens)}"
    )


if __name__ == "__main__":
    policy = load_policy()
    print(f"Policy version {policy.version}: {count_tokens(POLICY_FILE.read_text())} tokens")
    print(f"section-based: {_sizes(section_chunks(policy))}")
    print(f"fixed-size {MAX_TOKENS}/{OVERLAP_TOKENS}: {_sizes(fixed_size_chunks(policy))}")
