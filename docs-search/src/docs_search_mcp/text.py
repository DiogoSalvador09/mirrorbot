"""Turn a file into clean, overlapping chunks of text.

Bump CHUNKER_VERSION whenever anything here changes the output. It is stored with
every indexed file, so old chunks are rebuilt instead of living in the index forever.
"""

import codecs
import io
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from pypdf import PdfReader

CHUNKER_VERSION = "chunks-v2"
CHUNK_CHARS = 700  # new text in one chunk, at most
OVERLAP_CHARS = 120  # text repeated from just before it, at most
SMALLEST_CHUNK = 40

EXTENSIONS = {".txt", ".md", ".pdf"}

_URL = re.compile(r"https?://\S+")
_CONTENT = re.compile(r"(?:[\W_]*[^\W_]){3}")  # at least three letters or digits
# "Page 3" or "Page 3 of 9" anywhere in a line, or a line with only "3", "- 3 -" or "3 / 9".
_PAGE_NUMBER = re.compile(
    r"\b(?:page|pg\.?|p\.)\s*(\d+)\b|^\W*(\d{1,3})(?:\s*(?:/|of)\s*\d+)?\W*$", re.IGNORECASE
)


@dataclass(frozen=True)
class Chunk:
    text: str
    line: int  # where the new text starts, after the overlap. Within the page for a PDF
    page: int | None = None  # only PDFs have pages


def read_pages(data: bytes, extension: str) -> list[str]:
    """The clean text of a file, one item per page. A text file is a single page.
    Raises if a PDF cannot be read."""
    if extension != ".pdf":
        return [clean_text(decode(data))]
    pages = [page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages]
    # A damaged font can produce characters that cannot be stored as UTF-8.
    return clean_pages([page.encode("utf-8", "replace").decode("utf-8") for page in pages])


def decode(data: bytes) -> str:
    """Decode a text file, including the encodings Windows tools still produce."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# --- cleaning -----------------------------------------------------------------
# Printed pages repeat a header or footer. Left in, that text ends up in every chunk
# and competes with the real content. Removed lines become empty lines, so line
# numbers still match the original file.


def _looks_like_furniture(line: str) -> bool:
    """Short and not ending like a sentence, so a header rather than prose."""
    return 4 <= len(line) <= 100 and not line.endswith((".", "!", "?", '"', "'"))


def clean_text(text: str, min_repeats: int = 20) -> str:
    """Clean a text file. There are no page breaks to go by, so only drop a line that
    repeats many times. The high limit protects lists that repeat a line on purpose."""
    lines = [" ".join(line.split()) for line in text.splitlines()]
    counts = Counter(line for line in lines if _looks_like_furniture(line))
    return "\n".join("" if counts[line] >= min_repeats else line for line in lines)


def clean_pages(pages: list[str], edge: int = 2) -> list[str]:
    """Clean a PDF. A header or footer is a line in the first or last `edge` lines of at
    least half of the pages (and at least 3), or of 20 pages for a header that changes
    with each chapter. It must be the same line each time, apart from the page number."""
    split = [[" ".join(line.split()) for line in page.splitlines()] for page in pages]

    edges: list[dict[int, str]] = []  # for each page: line position -> what to compare
    for number, lines in enumerate(split):
        filled = [i for i, line in enumerate(lines) if line]
        edges.append(
            {
                i: _without_page_number(lines[i], number)
                for i in filled[:edge] + filled[-edge:]
                if _looks_like_furniture(lines[i]) or _PAGE_NUMBER.search(lines[i])
            }
        )
    counts = Counter(key for keys in edges for key in set(keys.values()))  # once per page
    needed = min(20, max(3, (len(pages) + 1) // 2))

    return [
        "\n".join("" if counts[keys.get(i)] >= needed else line for i, line in enumerate(lines))
        for lines, keys in zip(split, edges)
    ]


def _without_page_number(line: str, position: int) -> str:
    """Make "Page 3 of 9" and "Page 4 of 9" equal when they are on pages in a row.

    Only the page number is replaced, by its distance from the position of the page. All
    other numbers stay, so "Invoice 1001" and "Invoice 1002" are different lines.
    """
    match = _PAGE_NUMBER.search(line)
    if not match:
        return line
    start, end = match.span(match.lastindex)
    return f"{line[:start]}#{int(line[start:end]) - position}{line[end:]}"


def text_for_embedding(text: str) -> str:
    """URLs add noise to an embedding. They stay in the stored text, because a link can
    be the answer."""
    return _URL.sub(" ", text)


# --- chunking -----------------------------------------------------------------


def make_chunks(
    pages: list[str], fits: Callable[[str], bool], numbered: bool = False
) -> list[Chunk]:
    """Chunk each page on its own, so a page number is always exact."""
    return [
        Chunk(text, line, number if numbered else None)
        for number, page in enumerate(pages, start=1)
        for text, line in chunk_text(page, fits)
    ]


def chunk_text(text: str, fits: Callable[[str], bool]) -> Iterator[tuple[str, int]]:
    """Split clean text into (chunk, line where its new text starts) pairs.

    Every chunk is a slice of the text: some new text, plus a little of what comes just
    before it, so a fact that crosses a boundary can still be found. `fits` says if the
    model can read a chunk to the end.
    """
    text = text.rstrip()
    line = 1
    counted = 0  # newlines before this position are already in `line`
    overlap = start = _skip_space(text, 0)
    while start < len(text):
        overlap, end = _choose_slice(text, overlap, start, fits)
        line += text.count("\n", counted, start)
        counted = start
        chunk = text[overlap:end].strip()
        if _CONTENT.search(chunk):  # skip a lone page number or a row of dashes
            yield re.sub(r"\n{3,}", "\n\n", chunk), line
        overlap = _overlap_start(text, start, end)
        start = _skip_space(text, end)


def _choose_slice(
    text: str, overlap: int, start: int, fits: Callable[[str], bool]
) -> tuple[int, int]:
    """Where the chunk begins and ends. Tries less and less new text until it fits."""
    for begin in (overlap, start):  # some scripts need so many tokens that the overlap must go
        size = CHUNK_CHARS
        while size >= SMALLEST_CHUNK:
            end = _break_before(text, start, start + size)
            if fits(text[begin:end]):
                return begin, end
            size = size * 9 // 10
    return start, start + SMALLEST_CHUNK


def _break_before(text: str, start: int, limit: int) -> int:
    """The best place to stop at or before `limit`: the end of a paragraph, or else of a
    line, or else of a word."""
    if limit >= len(text):
        return len(text)
    end = text.rfind("\n\n", start, limit + 2)
    if end > start:
        # A heading belongs with the text after it, so stop before the heading instead.
        previous = text.rfind("\n\n", start, end)
        if previous > start and _is_heading(text[previous:end].strip()):
            return previous
        return end
    for separator in ("\n", " "):
        end = text.rfind(separator, start + (limit - start) // 2, limit + 1)
        if end > start:
            return end
    return limit


def _overlap_start(text: str, start: int, end: int) -> int:
    """Where the last OVERLAP_CHARS of text[start:end] begin, moved on to a whole word."""
    position = end - OVERLAP_CHARS
    if position <= start:
        return start
    if not text[position - 1].isspace():
        while position < end and not text[position].isspace():
            position += 1
        if position == end:  # one very long word
            return end - OVERLAP_CHARS
    return _skip_space(text, position)


def _skip_space(text: str, position: int) -> int:
    while position < len(text) and text[position].isspace():
        position += 1
    return position


def _is_heading(paragraph: str) -> bool:
    return "\n" not in paragraph and _looks_like_furniture(paragraph)
