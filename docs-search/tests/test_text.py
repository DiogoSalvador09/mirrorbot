import time
from pathlib import Path

import pytest

from docs_search_mcp import text as text_module
from docs_search_mcp.embedder import default_embedder
from docs_search_mcp.text import (
    CHUNK_CHARS,
    OVERLAP_CHARS,
    clean_pages,
    clean_text,
    decode,
    make_chunks,
    read_pages,
    text_for_embedding,
)

SAMPLE_PDF = Path(__file__).parents[1] / "sample_docs" / "kitchen-and-fire-safety.pdf"


def chunk_text(text, fits=lambda text: True):
    return list(text_module.chunk_text(text, fits))


def test_pdf_headers_and_numbered_footers_are_removed():
    pages = [f"Staff Manual\nTopic {n} is here.\nReal text.\nPage {n} of 4" for n in range(1, 5)]
    for number, page in enumerate(clean_pages(pages), start=1):
        assert page.split("\n") == ["", f"Topic {number} is here.", "Real text.", ""]


@pytest.mark.parametrize("line", ["{n}", "- {n} -", "{n} / 5", "{n} of 5", "PAGE {n}", "Memo, p. {n}"])
def test_page_number_styles_are_removed(line):
    pages = [f"Text of part {n}.\nMore text.\n{line.format(n=n + 7)}" for n in range(1, 6)]
    assert all(page.endswith("More text.\n") for page in clean_pages(pages))


def test_lines_that_differ_only_by_another_number_are_kept():
    pages = [
        f"Invoice {1000 + n}\nRoom {n}\nThanks.\nBye.\n{n * 40}\nTotal due: {n}5 EUR"
        for n in range(1, 5)
    ]
    assert clean_pages(pages) == pages


def test_a_repeated_line_in_the_middle_of_a_page_is_kept():
    pages = ["Title A\nx one.\nSame line\ny one.\nend A."] * 4
    assert all("Same line" in page for page in clean_pages(pages))


def test_two_pages_are_too_few_to_call_something_a_header():
    assert clean_pages(["Header\nOne."] * 2) == ["Header\nOne."] * 2


def test_text_file_keeps_line_numbers_when_a_header_is_removed():
    text = "\n".join(f"Annual Report\nParagraph {n}." for n in range(20))
    lines = clean_text(text).split("\n")
    assert "Annual Report" not in lines
    assert lines[39] == "Paragraph 19."


def test_text_file_keeps_lines_that_repeat_a_few_times_or_end_like_a_sentence():
    text = "\n".join(["One silver plate"] * 12 + ["And so it was."] * 30)
    assert clean_text(text) == text


def test_urls_are_only_removed_for_the_embedding():
    text = "Go to https://example.test/form today"
    assert "https" not in text_for_embedding(text)
    assert chunk_text(text) == [(text, 1)]


def test_short_paragraphs_share_a_chunk():
    assert chunk_text("First one.\n\nSecond one.") == [("First one.\n\nSecond one.", 1)]


def test_a_new_chunk_starts_with_the_tail_of_the_previous_one():
    first = "alpha " * 90 + "ending."
    second = "beta " * 90
    chunks = chunk_text(f"{first}\n\n{second}")
    assert len(chunks) == 2
    assert chunks[1][0].split("\n\n")[0].endswith("alpha ending.")
    assert chunks[1][1] == 3  # the line where the new text starts, not the overlap


def check_chunks(text, chunks):
    """Chunks are slices of the text that overlap a little and leave nothing out."""
    covered = 0
    for chunk, _ in chunks:
        assert len(chunk) <= CHUNK_CHARS + OVERLAP_CHARS + 1
        start = text.index(chunk, max(0, covered - OVERLAP_CHARS - 1))
        assert not text[covered:start].strip()
        covered = start + len(chunk)
    assert covered == len(text)


def test_a_long_paragraph_is_split_between_words_without_losing_any():
    words = [f"word{n}" for n in range(1000)]
    chunks = chunk_text(" ".join(words))
    check_chunks(" ".join(words), chunks)
    assert {word for chunk, _ in chunks for word in chunk.split()} == set(words)
    for (before, _), (after, _) in zip(chunks, chunks[1:]):
        assert after.split()[0] in before.split()  # there is an overlap


def test_text_without_spaces_is_still_split():
    text = "".join(chr(0x4E00 + n) for n in range(5000))
    check_chunks(text, chunk_text(text))


TABLE = "\n".join(f"{n:03} | {n * 7919 % 997}.{n % 90 + 10} | {n * 31 % 24}:{n % 60:02} | KX-{n * 57}" for n in range(200))
RUSSIAN = " ".join(f"Сотрудники гостиницы получают двадцать четыре дня отпуска, пункт {n}." for n in range(60))
KOREAN = " ".join(f"호텔 직원은 매년 휴가를 받습니다 {n}." for n in range(150))


@pytest.mark.parametrize("text", [TABLE, RUSSIAN, KOREAN], ids=["table", "russian", "korean"])
def test_no_chunk_is_longer_than_the_model_can_read(text):
    embedder = default_embedder()
    assert not embedder.fits(text[:CHUNK_CHARS])  # the character limit alone is not enough
    chunks = chunk_text(text, embedder.fits)
    assert all(embedder.fits(chunk) for chunk, _ in chunks)
    check_chunks(text, chunks)


def test_the_overlap_is_dropped_when_it_leaves_no_room():
    text = " ".join(f"w{n}" for n in range(500))
    chunks = chunk_text(text, fits=lambda text: len(text) <= 100)
    assert all(len(chunk) <= 100 for chunk, _ in chunks)
    check_chunks(text, chunks)


def test_line_numbers_are_right_and_fast_in_a_long_file():
    text = "\n\n".join(f"Paragraph {n}." for n in range(200_000))
    started = time.perf_counter()
    chunks = chunk_text(text)
    assert time.perf_counter() - started < 20  # about a second. It was minutes
    lines = text.split("\n")
    for chunk, line in chunks[:: len(chunks) // 50]:
        assert lines[line - 1] in chunk
    assert chunks[-1][0].endswith("Paragraph 199999.")


def test_a_heading_moves_to_the_chunk_with_its_text():
    chunks = chunk_text("Intro. " * 90 + "\n\n## Parking\n\n" + "Cars go here. " * 30)
    assert "## Parking" not in chunks[0][0]
    assert "## Parking\n\nCars go here." in chunks[1][0]


def test_a_heading_at_the_very_end_is_not_lost():
    assert chunk_text("Some text here.\n\n## The end")[-1][0].endswith("## The end")


@pytest.mark.parametrize("text", ["", "  \n\n ", "12\n\n---"])
def test_text_without_content_gives_no_chunks(text):
    assert chunk_text(text) == []


def test_a_table_with_only_numbers_is_kept():
    assert chunk_text("A1 | 1200\nB2 | 1350") == [("A1 | 1200\nB2 | 1350", 1)]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_common_windows_encodings(encoding):
    assert decode("Café menu".encode(encoding)) == "Café menu"


def test_sample_pdf_has_exact_pages_and_no_headers():
    pages = read_pages(SAMPLE_PDF.read_bytes(), ".pdf")
    chunks = make_chunks(pages, lambda text: True, numbered=True)
    assert {chunk.page for chunk in chunks} == {1, 2, 3, 4, 5}
    assert [chunk.page for chunk in chunks if "bandstand" in chunk.text] == [4]
    assert not any("Safety Manual" in c.text or "Internal use" in c.text for c in chunks)


def test_invalid_characters_from_a_pdf_are_replaced(monkeypatch):
    class Page:
        def extract_text(self):
            return "Broken \ud800 letter"

    class Reader:
        def __init__(self, stream):
            self.pages = [Page()]

    monkeypatch.setattr("docs_search_mcp.text.PdfReader", Reader)
    assert read_pages(b"", ".pdf") == ["Broken ? letter"]
