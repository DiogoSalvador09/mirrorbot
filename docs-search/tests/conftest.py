import re
import subprocess
import sys
import zlib
from contextlib import contextmanager

import numpy as np
import pytest

from docs_search_mcp.embedder import normalise
from docs_search_mcp.index import DocumentIndex


class WordEmbedder:
    """A fast stand-in for the model: texts that share words get similar vectors."""

    name = "word-counts"
    min_score = 0.3

    def __init__(self):
        self.embedded = []  # every document text that was sent to the "model"

    def _vectors(self, texts):
        vectors = np.zeros((len(texts), 4096), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in re.findall(r"\w+", text.lower()):
                vectors[row, zlib.crc32(word.encode()) % 4096] += 1
        return normalise(vectors)

    def fits(self, text):
        return True

    def embed_documents(self, texts):
        self.embedded += texts
        return self._vectors(texts)

    def embed_query(self, text):
        return self._vectors([text])[0]


@contextmanager
def blocked(path):
    """Take away the right to read a file or list a folder, then give it back."""
    if sys.platform == "win32":
        everyone = "*S-1-1-0"

        def icacls(*arguments):
            subprocess.run(["icacls", str(path), *arguments], check=True, capture_output=True)

        icacls("/deny", f"{everyone}:(RD)")
        try:
            yield
        finally:
            icacls("/remove:d", everyone)
    else:  # has no effect when the tests run as root
        mode = path.stat().st_mode
        path.chmod(0)
        try:
            yield
        finally:
            path.chmod(mode)


@pytest.fixture
def docs(tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    return folder


@pytest.fixture
def make_index(docs, tmp_path):
    def make(**options):
        embedder = options.pop("embedder", None) or WordEmbedder()
        return DocumentIndex(docs, embedder, tmp_path / "index", **options)

    return make
