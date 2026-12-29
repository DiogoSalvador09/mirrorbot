import pytest

from docs_search_mcp.cli import main


@pytest.mark.parametrize("value", ["nan", "inf", "2", "abc"])
def test_an_impossible_cutoff_is_refused(value, docs, capsys):
    with pytest.raises(SystemExit):
        main(["list", "--docs", str(docs), "--min-score", value])
    assert "--min-score" in capsys.readouterr().err


def test_a_missing_folder_gives_one_line(tmp_path, capsys):
    assert main(["list", "--docs", str(tmp_path / "none")]) == 1
    assert capsys.readouterr().err.count("\n") == 1


def test_a_failed_model_download_gives_one_line(docs, tmp_path, capsys, monkeypatch):
    def no_internet(*args, **kwargs):
        raise ValueError("Could not load model from any source.")

    monkeypatch.setattr("fastembed.TextEmbedding", no_internet)
    (docs / "a.txt").write_text("hello world")
    assert main(["index", "--docs", str(docs), "--index-dir", str(tmp_path / "index")]) == 1
    error = capsys.readouterr().err
    assert error.count("\n") == 1
    assert "internet" in error
