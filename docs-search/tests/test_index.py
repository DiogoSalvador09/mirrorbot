import os
import subprocess
import sys

import pytest
from fpdf import FPDF

from docs_search_mcp.errors import UserError
from docs_search_mcp.index import DocumentIndex

from conftest import WordEmbedder, blocked


def sources(result):
    return [hit.source for hit in result.hits]


def test_search_returns_the_best_match_first(docs, make_index):
    (docs / "pets.md").write_text("Dogs may sleep in the garden rooms.")
    (docs / "pool.txt").write_text("The garden pool opens at nine.")
    index = make_index()
    index.sync()
    result = index.search("which rooms may dogs sleep in")
    assert sources(result)[0] == "pets.md"
    assert result.hits[0].score == pytest.approx(result.best_score)


def test_cutoff_drops_weak_matches_but_reports_the_best_score(docs, make_index):
    (docs / "pets.md").write_text("Dogs may sleep in the garden rooms.")
    index = make_index()
    index.sync()
    result = index.search("volcano eruption in Iceland")
    assert result.hits == []
    assert 0 < result.best_score < index.min_score


def test_a_score_equal_to_the_cutoff_passes(docs, make_index):
    (docs / "a.txt").write_text("hello world")
    make_index().sync()
    score = make_index().search("hello there").best_score
    assert make_index(min_score=score).search("hello there").hits
    assert not make_index(min_score=score + 0.001).search("hello there").hits


def test_top_k_limits_the_results(docs, make_index):
    for n in range(5):
        (docs / f"{n}.txt").write_text(f"hello world {n}")
    index = make_index()
    index.sync()
    assert len(index.search("hello world", top_k=3).hits) == 3


def test_empty_folder(make_index):
    index = make_index()
    index.sync()
    assert index.search("anything").best_score is None


def test_only_new_and_changed_files_are_embedded(docs, make_index):
    (docs / "a.txt").write_text("first version")
    (docs / "b.txt").write_text("never changes")
    index = make_index()
    assert index.sync().indexed == ["a.txt", "b.txt"]

    index.embedder.embedded.clear()
    (docs / "a.txt").write_text("second version, longer")
    report = index.sync()
    assert (report.indexed, report.unchanged) == (["a.txt"], 1)
    assert index.embedder.embedded == ["second version, longer"]


def test_an_edit_with_the_same_number_of_chunks_is_visible(docs, make_index):
    (docs / "a.txt").write_text("the code is apple")
    index = make_index()
    index.sync()
    index.search("the code is")  # fills the in-memory copy
    (docs / "a.txt").write_text("the code is cherry")
    index.sync()
    assert index.search("the code is").hits[0].text == "the code is cherry"


def test_an_update_by_another_process_is_visible(docs, make_index):
    (docs / "a.txt").write_text("the code is apple")
    one, other = make_index(), make_index()
    one.sync()
    one.search("the code is")
    (docs / "a.txt").write_text("the code is cherry")
    other.sync()
    assert one.search("the code is").hits[0].text == "the code is cherry"


def test_a_touched_file_is_not_embedded_again(docs, make_index):
    path = docs / "a.txt"
    path.write_text("same content")
    index = make_index()
    index.sync()
    index.embedder.embedded.clear()
    os.utime(path, (1, 1))
    assert index.sync().unchanged == 1
    assert index.embedder.embedded == []


def test_verify_finds_a_change_that_kept_size_and_time(docs, make_index):
    path = docs / "a.txt"
    path.write_text("code 1111 here")
    index = make_index()
    index.sync()
    stat = path.stat()
    path.write_text("code 2222 here")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert index.sync().indexed == []
    assert index.sync(verify=True).indexed == ["a.txt"]


def test_deleted_files_leave_the_index(docs, make_index):
    (docs / "a.txt").write_text("hello world")
    index = make_index()
    index.sync()
    (docs / "a.txt").unlink()
    assert index.sync().removed == ["a.txt"]
    assert index.search("hello world").best_score is None
    assert index.list_documents() == []


def test_a_new_model_rebuilds_the_index(docs, make_index):
    (docs / "a.txt").write_text("hello world")
    make_index().sync()
    other_model = WordEmbedder()
    other_model.name = "another-model"
    assert make_index(embedder=other_model).sync().indexed == ["a.txt"]


def test_a_broken_pdf_is_reported_and_does_not_stop_the_rest(docs, make_index):
    (docs / "a-broken.pdf").write_bytes(b"this is not a pdf")
    (docs / "b.txt").write_text("hello world")
    index = make_index()
    report = index.sync()
    assert report.indexed == ["b.txt"]
    assert "could not read" in report.problems["a-broken.pdf"]
    assert "a-broken.pdf" in index.sync().problems  # still reported on the next run
    assert index.list_documents()[0].problem


def test_a_partly_scanned_pdf_is_searchable_and_reported(docs, make_index):
    pdf = FPDF()
    pdf.set_font("Helvetica")
    for page in range(10):
        pdf.add_page()
        if page == 3:
            pdf.cell(text="The only page with text")
    pdf.output(str(docs / "scan.pdf"))
    index = make_index()
    report = index.sync()
    assert report.indexed == ["scan.pdf"]
    assert report.problems["scan.pdf"].startswith("9 of 10 pages have no text")
    assert index.list_documents()[0].problem == report.problems["scan.pdf"]
    assert index.search("the only page with text").hits[0].page == 4


def test_vectors_of_another_size_are_not_loaded(docs, make_index):
    (docs / "a.txt").write_text("hello world")
    (docs / "b.txt").write_text("hello moon")
    make_index().sync()

    class SmallEmbedder(WordEmbedder):
        name = "small"

        def _vectors(self, texts):
            return super()._vectors(texts)[:, :64]

    index = make_index(embedder=SmallEmbedder(), min_score=-1)
    with blocked(docs / "b.txt"):
        index.sync()
        assert sources(index.search("hello")) == ["a.txt"]
        assert "cannot be searched yet" in index.unavailable["b.txt"]
        assert [d.chunks for d in index.list_documents()] == [1, 0]


# --- files and folders that cannot be opened ----------------------------------


def test_a_missing_docs_folder_does_not_wipe_the_index(docs, make_index):
    (docs / "a.txt").write_text("hello world")
    index = make_index()
    index.sync()
    docs.rename(docs.with_name("moved"))
    with pytest.raises(UserError, match="not available"):
        index.sync()
    docs.with_name("moved").rename(docs)
    assert index.sync().unchanged == 1


def test_files_in_a_blocked_folder_are_kept_and_reported(docs, make_index):
    (docs / "sub" / "deep").mkdir(parents=True)
    (docs / "sub" / "deep" / "a.txt").write_text("hello world")
    (docs / "sub2.txt").write_text("another file")
    index = make_index()
    index.sync()
    (docs / "sub2.txt").unlink()
    with blocked(docs / "sub"):
        report = index.sync()
        assert report.removed == ["sub2.txt"]
        assert set(report.problems) == {"sub/", "sub/deep/a.txt"}
        assert sources(index.search("hello world")) == ["sub/deep/a.txt"]
    assert index.sync().problems == {}


def test_a_new_file_that_cannot_be_opened_is_listed(docs, make_index):
    (docs / "a.txt").write_text("hello world")
    index = make_index()
    with blocked(docs / "a.txt"):
        index.sync()
        [document] = index.list_documents()
        assert (document.source, document.chunks) == ("a.txt", 0)
        assert "could not open" in document.problem
    assert index.sync().indexed == ["a.txt"]
    assert index.list_documents()[0].problem is None


def test_old_text_of_a_locked_file_comes_with_a_warning(docs, make_index):
    (docs / "a.txt").write_text("the code is apple")
    index = make_index()
    index.sync()
    (docs / "a.txt").write_text("the code is now cherry")
    with blocked(docs / "a.txt"):
        index.sync()
        assert index.search("the code is").hits[0].text == "the code is apple"
        assert "earlier version" in index.unavailable["a.txt"]
        assert index.list_documents()[0].problem == index.unavailable["a.txt"]
    index.sync()
    assert index.unavailable == {}


# --- path safety --------------------------------------------------------------


def test_only_supported_visible_files_are_found(docs, make_index):
    (docs / "sub").mkdir()
    (docs / ".git").mkdir()
    for name in ("sub/a.MD", ".git/b.txt", ".secret.txt", "c.env", "d.docx"):
        (docs / name).write_text("some text")
    assert list(make_index().find_files()[0]) == ["sub/a.MD"]


def link_folder(link, target):
    """A junction on Windows, because it needs no admin rights. A symlink elsewhere."""
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True
        )
    else:
        link.symlink_to(target, target_is_directory=True)


def test_a_linked_folder_cannot_expose_files_outside(docs, tmp_path, make_index):
    outside = tmp_path / "private"
    outside.mkdir()
    (outside / "salary.txt").write_text("secret salary list")
    link_folder(docs / "shortcut", outside)
    assert (docs / "shortcut" / "salary.txt").exists()  # the link itself works
    index = make_index()
    index.sync()
    assert index.list_documents() == []


def test_a_link_back_to_the_folder_does_not_loop(docs, make_index):
    (docs / "a.txt").write_text("hello world")
    link_folder(docs / "loop", docs)
    assert list(make_index().find_files()[0]) == ["a.txt"]


def test_a_linked_file_cannot_expose_a_file_outside(docs, tmp_path, make_index):
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    try:
        (docs / "link.txt").symlink_to(secret)
    except OSError:
        pytest.skip("this Windows account may not create file symlinks")
    assert make_index().find_files()[0] == {}


def test_the_folder_must_exist(tmp_path):
    with pytest.raises(UserError, match="not available"):
        DocumentIndex(tmp_path / "missing", WordEmbedder(), tmp_path / "index")
