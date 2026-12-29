"""End to end: start the real server as a subprocess and talk to it over stdio.

Uses the real embedding model, which is downloaded on the first run (about 90 MB).
"""

import asyncio
import shutil
import sys
from pathlib import Path

from conftest import WordEmbedder, blocked
from mcp import Client, StdioServerParameters

from docs_search_mcp.server import build_server

SAMPLE_DOCS = Path(__file__).parents[1] / "sample_docs"


def test_server_over_stdio(tmp_path):
    docs = tmp_path / "my docs"  # a space in the path is normal on Windows
    shutil.copytree(SAMPLE_DOCS, docs)
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "docs_search_mcp", "serve", "--docs", str(docs)]
        + ["--index-dir", str(tmp_path / "index")],
    )

    async def session():
        async with Client(server) as client:
            tools = {tool.name for tool in (await client.list_tools()).tools}
            assert tools == {"search_documents", "list_documents", "reindex"}

            async def search(query, **options):
                result = await client.call_tool("search_documents", {"query": query, **options})
                assert not result.is_error, result.content
                return result.structured_content

            found = await search("How do I put out a pan of burning oil?")
            best = found["results"][0]
            assert best["source"] == "kitchen-and-fire-safety.pdf"
            assert best["page"] == 4
            assert "fire blanket" in best["text"]
            assert best["score"] >= 0.32

            nothing = await search("What is the capital of Mongolia?")
            assert nothing["results"] == []
            assert "No passage passed the relevance cutoff" in nothing["message"]

            # A new file is searchable without calling reindex.
            (docs / "parking.txt").write_text("Guests can park their car behind the bakery.")
            parking = await search("Where can guests park their car?", top_k=1)
            assert parking["results"][0]["source"] == "parking.txt"

            listed = (await client.call_tool("list_documents", {})).structured_content
            assert len(listed["documents"]) == 5

            (docs / "parking.txt").unlink()
            report = (await client.call_tool("reindex", {})).structured_content
            assert report["removed"] == ["parking.txt"]
            assert report["unchanged"] == 4

            for arguments in ({"query": "  "}, {"query": "leave", "top_k": 0}):
                assert (await client.call_tool("search_documents", arguments)).is_error

    asyncio.run(asyncio.wait_for(session(), timeout=300))


def test_claude_sees_warnings_and_clear_errors(docs, make_index):
    """The server object in memory, without a subprocess."""
    (docs / "a.txt").write_text("the code is apple")
    server = build_server(make_index(embedder=WordEmbedder()))

    async def session():
        async with Client(server) as client:

            async def search():
                return await client.call_tool("search_documents", {"query": "the code is"})

            assert (await search()).structured_content["warnings"] == []

            (docs / "a.txt").write_text("the code is now cherry")
            with blocked(docs / "a.txt"):
                [warning] = (await search()).structured_content["warnings"]
                assert warning.startswith("a.txt: could not open")

            docs.rename(docs.with_name("moved"))
            result = await search()
            assert result.is_error
            assert "documents folder is not available" in result.content[0].text

    asyncio.run(session())
