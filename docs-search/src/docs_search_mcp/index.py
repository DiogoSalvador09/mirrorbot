"""The index: which files are known, their chunks and vectors, and the search itself."""

import hashlib
import logging
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .embedder import Embedder
from .errors import UserError
from .text import CHUNKER_VERSION, EXTENSIONS, make_chunks, read_pages, text_for_embedding

log = logging.getLogger(__name__)

INDEX_DIR = Path.home() / ".cache" / "docs-search-mcp" / "indexes"

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    source TEXT PRIMARY KEY, sha256 TEXT, size INTEGER, mtime_ns INTEGER,
    tag TEXT, chunks INTEGER, problem TEXT
);
CREATE TABLE IF NOT EXISTS chunks (
    source TEXT, position INTEGER, page INTEGER, line INTEGER, text TEXT, vector BLOB,
    PRIMARY KEY (source, position)
);
CREATE TABLE IF NOT EXISTS revision (id INTEGER PRIMARY KEY CHECK (id = 1), number INTEGER);
INSERT OR IGNORE INTO revision VALUES (1, 0);
"""


@dataclass(frozen=True)
class Hit:
    text: str
    source: str
    page: int | None
    line: int  # where the new text starts, after the overlap
    score: float


@dataclass(frozen=True)
class SearchResult:
    hits: list[Hit]  # best first, all at or above the cutoff
    best_score: float | None  # best score before the cutoff, None if the index is empty


@dataclass(frozen=True)
class Document:
    source: str
    chunks: int  # how many can be searched
    problem: str | None


@dataclass
class SyncReport:
    indexed: list[str] = field(default_factory=list)
    unchanged: int = 0
    removed: list[str] = field(default_factory=list)
    problems: dict[str, str] = field(default_factory=dict)


class DocumentIndex:
    def __init__(
        self,
        root: Path,
        embedder: Embedder,
        index_dir: Path = INDEX_DIR,
        min_score: float | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise UserError(f"The documents folder is not available: {root}")
        self.embedder = embedder
        self.min_score = embedder.min_score if min_score is None else min_score
        self._tag = f"{embedder.name}/{CHUNKER_VERSION}"

        # One database per folder, kept outside the folder so documents stay untouched.
        folder_id = hashlib.sha256(os.path.normcase(self.root).encode()).hexdigest()[:16]
        index_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = index_dir / f"{folder_id}.db"
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)

        # Files and folders the last sync could not open, with the reason. A file that was
        # indexed before keeps its old text, so callers should pass this on as a warning.
        self.unavailable: dict[str, str] = {}

        self._lock = threading.RLock()  # MCP runs each tool call in a worker thread
        self._cached_revision = -1
        self._rows: list[tuple] = []
        self._matrix = np.empty((0, 0), dtype=np.float32)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """One transaction. Closing matters: Windows locks files that are still open."""
        db = sqlite3.connect(self.db_path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    # --- indexing -------------------------------------------------------------

    def find_files(self) -> tuple[dict[str, Path], list[str]]:
        """Supported files by relative path, and the subfolders that could not be opened.

        Links are skipped. A symlink or a Windows junction could point outside the folder,
        or back to a parent and never end. Hidden files and folders are skipped too.
        """
        found: dict[str, Path] = {}
        blocked: list[str] = []

        def on_error(error: OSError) -> None:  # without this, os.walk hides the problem
            folder = Path(error.filename)
            if folder == self.root:
                raise UserError(f"The documents folder is not available: {self.root}") from error
            blocked.append(folder.relative_to(self.root).as_posix() + "/")

        for folder, subfolders, names in os.walk(self.root, onerror=on_error):
            here = Path(folder)
            subfolders[:] = [n for n in subfolders if n[0] != "." and _is_real(here / n)]
            for name in names:
                path = here / name
                if name[0] != "." and path.suffix.lower() in EXTENSIONS and _is_real(path):
                    found[path.relative_to(self.root).as_posix()] = path
        return dict(sorted(found.items())), sorted(blocked)

    def sync(self, verify: bool = False) -> SyncReport:
        """Bring the index up to date with the folder.

        A file with the same size and modified time is taken as unchanged. With `verify`,
        every file is read and hashed instead. Each file is committed on its own, so one
        broken file or an interrupted run does not lose the rest. A file is only removed
        from the index if its folder could be read and the file was not there.
        """
        report = SyncReport()
        with self._lock:
            with self._connect() as db:
                known = {
                    source: rest
                    for source, *rest in db.execute(
                        "SELECT source, sha256, size, mtime_ns, tag, problem FROM files"
                    )
                }
            files, blocked = self.find_files()
            unavailable = {folder: "could not open this folder" for folder in blocked}

            for source, path in files.items():
                sha256, size, mtime_ns, tag, problem = known.get(source, [None] * 5)
                try:
                    stat = path.stat()
                    same_stat = (stat.st_size, stat.st_mtime_ns) == (size, mtime_ns)
                    if tag == self._tag and same_stat and not verify:
                        report.unchanged += 1
                        if problem:
                            report.problems[source] = problem
                        continue
                    data = path.read_bytes()
                except OSError as error:
                    # Perhaps open in another program. Keep the old version, retry next time.
                    unavailable[source] = _describe(error.strerror, tag == self._tag)
                    continue

                new_sha256 = hashlib.sha256(data).hexdigest()
                if tag == self._tag and new_sha256 == sha256:
                    with self._connect() as db:
                        db.execute(
                            "UPDATE files SET size = ?, mtime_ns = ? WHERE source = ?",
                            (stat.st_size, stat.st_mtime_ns, source),
                        )
                    report.unchanged += 1
                    if problem:
                        report.problems[source] = problem
                    continue

                chunks, problem = self._index_file(
                    source, data, (new_sha256, stat.st_size, stat.st_mtime_ns)
                )
                if problem:
                    report.problems[source] = problem
                if chunks:
                    report.indexed.append(source)

            missing = [source for source in known if source not in files]
            for source in missing:
                if source.startswith(tuple(blocked)):
                    was_current = known[source][3] == self._tag
                    unavailable[source] = _describe("its folder is blocked", was_current)
                else:
                    report.removed.append(source)
            if report.removed:
                with self._connect() as db:
                    for source in report.removed:
                        db.execute("DELETE FROM chunks WHERE source = ?", (source,))
                        db.execute("DELETE FROM files WHERE source = ?", (source,))
                    _bump_revision(db)
            self.unavailable = unavailable
            report.problems |= unavailable

        for source, problem in report.problems.items():
            log.warning("%s: %s", source, problem)
        return report

    def _index_file(
        self, source: str, data: bytes, fingerprint: tuple
    ) -> tuple[int, str | None]:
        """Replace one file in the index. Returns the number of chunks, and a problem if
        some text is missing."""
        extension = Path(source).suffix.lower()
        pages, problem = [], None
        try:
            pages = read_pages(data, extension)
        except Exception as error:  # pypdf raises many types on a damaged file
            problem = f"could not read: {error}"
        chunks = make_chunks(pages, self.embedder.fits, numbered=extension == ".pdf")
        empty_pages = len(pages) - len({chunk.page for chunk in chunks})
        if not problem and not chunks:
            problem = "no text found (empty, or a scanned PDF)"
        elif empty_pages:
            problem = f"{empty_pages} of {len(pages)} pages have no text (empty or scanned)"

        vectors = (
            self.embedder.embed_documents([text_for_embedding(c.text) for c in chunks])
            if chunks
            else []
        )
        with self._connect() as db:
            db.execute("DELETE FROM chunks WHERE source = ?", (source,))
            db.executemany(
                "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (source, i, chunk.page, chunk.line, chunk.text, vector.tobytes())
                    for i, (chunk, vector) in enumerate(zip(chunks, vectors))
                ],
            )
            db.execute(
                "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?, ?)",
                (source, *fingerprint, self._tag, len(chunks), problem),
            )
            _bump_revision(db)
        return len(chunks), problem

    # --- reading --------------------------------------------------------------

    def list_documents(self) -> list[Document]:
        """Every file seen by the last sync, including those that could not be opened."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT source, CASE tag WHEN ? THEN chunks ELSE 0 END, problem FROM files",
                (self._tag,),
            ).fetchall()
        documents = {source: Document(source, chunks, problem) for source, chunks, problem in rows}
        for source, reason in self.unavailable.items():
            chunks = documents[source].chunks if source in documents else 0
            documents[source] = Document(source, chunks, reason)
        return sorted(documents.values(), key=lambda document: document.source)

    def search(self, query: str, top_k: int = 4) -> SearchResult:
        """The `top_k` closest chunks, without those that score below the cutoff."""
        with self._lock:
            self._refresh_matrix()
            if not self._rows:
                return SearchResult([], None)
            # Every vector has length 1, so this dot product is the cosine similarity.
            scores = self._matrix @ self.embedder.embed_query(text_for_embedding(query))
            order = np.argsort(-scores)[:top_k]
            hits = [
                Hit(text, source, page, line, float(scores[i]))
                for i in order
                if scores[i] >= self.min_score
                for source, page, line, text in [self._rows[i]]
            ]
            return SearchResult(hits, float(scores[order[0]]))

    def _refresh_matrix(self) -> None:
        """Keep vectors in memory until the revision changes. A counter also notices an
        edit that leaves the number of chunks the same, or one made by another process."""
        with self._connect() as db:
            revision = db.execute("SELECT number FROM revision").fetchone()[0]
            if revision == self._cached_revision:
                return
            # Vectors from another model can have another length and never compare.
            rows = db.execute(
                "SELECT source, page, line, text, vector FROM chunks JOIN files USING (source) "
                "WHERE tag = ? ORDER BY source, position",
                (self._tag,),
            ).fetchall()
        self._rows = [row[:4] for row in rows]
        if rows:
            self._matrix = np.stack([np.frombuffer(row[4], dtype=np.float32) for row in rows])
        self._cached_revision = revision


def _bump_revision(db: sqlite3.Connection) -> None:
    db.execute("UPDATE revision SET number = number + 1")


def _describe(reason: str, searchable: bool) -> str:
    if searchable:
        return f"could not open: {reason}. Searches use the text from an earlier version"
    return f"could not open: {reason}. It cannot be searched yet"


def _is_real(path: Path) -> bool:
    """False for links and junctions: they resolve to somewhere else."""
    try:
        return path.resolve() == path
    except OSError:
        return False
