"""Document embeddings cached on disk, keyed by a hash of the model and the text."""

import hashlib
import json
from pathlib import Path

from langchain_core.embeddings import Embeddings


class CachedEmbeddings(Embeddings):
    """Embeds only texts not seen before. Queries are not cached."""

    def __init__(self, inner: Embeddings, model: str, path: Path) -> None:
        self.inner = inner
        self.model = model
        self.path = path
        self.cache: dict[str, list[float]] = json.loads(path.read_text()) if path.exists() else {}

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model}\n{text}".encode()).hexdigest()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        missing = list(dict.fromkeys(t for t in texts if self._key(t) not in self.cache))
        if missing:
            for text, vector in zip(missing, self.inner.embed_documents(missing), strict=True):
                self.cache[self._key(text)] = vector
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.cache))
        return [self.cache[self._key(t)] for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.inner.embed_query(text)
