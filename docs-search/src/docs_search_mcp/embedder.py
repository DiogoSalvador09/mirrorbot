"""Text to vectors. The rest of the project only knows the small Embedder interface."""

from pathlib import Path
from typing import Protocol

import numpy as np

from .errors import UserError

MODEL_CACHE = Path.home() / ".cache" / "docs-search-mcp" / "models"


class Embedder(Protocol):
    name: str  # stored with every indexed file, so changing the model rebuilds the index
    min_score: float  # the cutoff belongs to the model: each one has its own score range

    def fits(self, text: str) -> bool:
        """False if the model would ignore the end of this text."""
        ...

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        """One L2-normalised float32 row per text."""
        ...

    def embed_query(self, text: str) -> np.ndarray:
        """One L2-normalised float32 vector."""
        ...


class LocalEmbedder:
    """Runs a small ONNX model on the CPU. Downloaded once, then used offline."""

    def __init__(self, model: str, min_score: float) -> None:
        self.name = model
        self.min_score = min_score
        self._model = None

    def _load(self):
        if self._model is None:  # loaded on first use, so the server starts at once
            from fastembed import TextEmbedding
            from loguru import logger

            logger.disable("fastembed")  # its download errors are replaced by the one below
            try:
                self._model = TextEmbedding(self.name, cache_dir=str(MODEL_CACHE))
            except Exception as error:  # fastembed raises many types when a download fails
                raise UserError(
                    f"Could not load the embedding model {self.name}. The first run needs an "
                    "internet connection to download it. Check the connection and try again."
                ) from error
        return self._model

    def fits(self, text: str) -> bool:
        # The model's own tokenizer cuts a text at the model's limit and keeps what it cut.
        return not self._load().model.tokenizer.encode(text).overflowing

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return normalise(np.stack(list(self._load().passage_embed(texts, batch_size=32))))

    def embed_query(self, text: str) -> np.ndarray:
        return normalise(np.stack(list(self._load().query_embed(text))))[0]


def normalise(vectors: np.ndarray) -> np.ndarray:
    """Scale rows to length 1, so a dot product is the cosine similarity."""
    vectors = vectors.astype(np.float32)
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(lengths == 0, 1, lengths)


def default_embedder() -> LocalEmbedder:
    # The cutoff was measured for this model with eval/run_eval.py. Measure it again
    # before changing the model: another one can need a cutoff twice as high.
    return LocalEmbedder("sentence-transformers/all-MiniLM-L6-v2", min_score=0.32)
