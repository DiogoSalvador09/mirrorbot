# Document search (MCP)

Search a folder of documents by meaning, from Claude Desktop or Claude Code.

This is a small [MCP](https://modelcontextprotocol.io) server written in Python. You point it at a folder with `.txt`, `.md` and `.pdf` files. Claude can then ask it questions and get back the passages that match, with the file, the page or line, and a score. If nothing is close enough, the server says so.

The embedding model runs on your own computer. There is no API key and no cost per search. The passages that match are sent to Claude, because Claude has to read them to answer.

## Quick start

You need Python 3.11 or newer. These commands are for PowerShell on Windows.

```powershell
git clone https://github.com/DiogoSalvador09/mirrorbot
cd mirrorbot\docs-search
py -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\docs-search index --docs sample_docs
.venv\Scripts\docs-search search --docs sample_docs "Can a guest bring a dog?"
```

On macOS or Linux, use `python3 -m venv .venv` and `.venv/bin/` instead of `.venv\Scripts\`.

The first run downloads the model, about 90 MB. You may see a warning about unauthenticated requests and `HF_TOKEN`. It is harmless: the model is public and no account is needed. After the download, everything works offline. Do this step before you connect Claude, so the first question does not have to wait for the download.

## Connect it to Claude

Use full paths. Claude starts the server from a different folder.

**Claude Code**

```powershell
claude mcp add docs-search -- C:\path\to\mirrorbot\docs-search\.venv\Scripts\docs-search.exe serve --docs C:\path\to\documents
```

Type `/mcp` in Claude Code to check that it is connected.

**Claude Desktop**

Open `%APPDATA%\Claude\claude_desktop_config.json` (on macOS, `~/Library/Application Support/Claude/claude_desktop_config.json`) and add this. Backslashes must be doubled in JSON.

```json
{
  "mcpServers": {
    "docs-search": {
      "command": "C:\\path\\to\\mirrorbot\\docs-search\\.venv\\Scripts\\docs-search.exe",
      "args": ["serve", "--docs", "C:\\path\\to\\documents"]
    }
  }
}
```

Quit Claude Desktop fully and open it again.

## Tools

| Tool | What it does |
| --- | --- |
| `search_documents(query, top_k=4)` | Returns passages with text, source file, page (PDF only), line and score. Warns about files it could not open |
| `list_documents()` | Lists the files, and says why text from a file may be missing or out of date |
| `reindex()` | Reads every file again to look for changes. Rarely needed |

New, changed and deleted files are picked up before each search. If a file is locked by another program, searches use the text from the last time it could be read, with a warning. If the whole folder is not available, for example on an unplugged drive, you get an error and the index is kept.

## How it works

```mermaid
flowchart LR
    subgraph indexing ["Indexing, only for new or changed files"]
        A[Files in the folder] --> B[Clean and split into chunks]
        B --> C[Local embedding model]
        C --> D[(SQLite)]
    end
    subgraph searching ["Searching"]
        E[Claude] -->|question| F[MCP server]
        F --> G[Local embedding model]
        G --> H[Compare with every chunk]
        D --> H
        H --> I{"Score at or above the cutoff?"}
        I -->|yes| J[Passages with source and score]
        I -->|no| K[Nothing found]
    end
    J --> E
    K --> E
```

1. **Clean.** Headers and footers that repeat on PDF pages are removed. Otherwise they end up in many chunks and compete with the real text. The page number may change from page to page. Any other difference means that the line is kept.
2. **Split.** The text is cut into chunks of up to 700 new characters, at the end of a paragraph if possible. Each chunk also starts with up to 120 characters from just before it, so a fact on the border is not lost. The model can only read 256 tokens (pieces of words). Its own tokenizer checks each chunk, and a chunk that is too long is made shorter. A heading stays with the text below it. PDF pages are split one at a time, so page numbers are exact.
3. **Embed.** A small model, `all-MiniLM-L6-v2`, turns each chunk into 384 numbers. Texts with a similar meaning get similar numbers.
4. **Store.** Chunks and vectors go into one SQLite file per folder, under `~/.cache/docs-search-mcp`. Nothing is written to your documents folder. **The index contains the text of your documents, not encrypted.** Delete that folder to remove it. Each file is stored with its hash, the model name and the chunker version. If one of them changes, only the affected files are indexed again.
5. **Search.** The question is embedded in the same way and compared with every chunk by cosine similarity. Chunks below the cutoff are dropped.

The code is in `src/docs_search_mcp`: `text.py` (clean and split), `embedder.py`, `index.py` (store and search), `server.py` (MCP tools), `cli.py` and `errors.py`.

### File access

The tools do not accept a file path, so Claude cannot ask for a file by name. The server only reads supported files inside the folder you chose. It skips hidden files, and it skips symlinks and Windows junctions, because they can point somewhere else.

## Measured results

`sample_docs` has four documents about a fictional hotel, 20 chunks in total. `eval/questions.json` has 44 questions. Some have an answer in the documents and some do not.

**The set is small. The documents and questions are invented for this project. The results show how the parts behave. They do not predict the quality on your documents.** With only 20 chunks, finding the right one in the top 5 is also much easier than in a large collection.

The 30 questions in the tuning set were used to choose the model, the chunk size and the cutoff, and to test the rule that keeps a heading with its text. The 14 held-out questions were added in a later commit, and those choices did not change after that. The splitting code did change later, to fix bugs. All results below are from the current code. A hit means that the passage contains the exact fact, not only that it comes from the right file.

| Retrieval, before the cutoff | Tuning set | Held-out set |
| --- | --- | --- |
| Hit rate at 1 | 15/18 (83%) | 6/8 (75%) |
| Hit rate at 3 | 18/18 (100%) | 8/8 (100%) |
| Hit rate at 5 | 18/18 (100%) | 8/8 (100%) |
| Mean reciprocal rank | 0.917 | 0.854 |

The cutoff is **0.32**. "Near" questions sound like they belong in the documents, such as "Where can guests park their car?". "Far" questions are about something else, such as the capital of Mongolia.

| With the cutoff at 0.32 | Tuning set | Held-out set |
| --- | --- | --- |
| Answerable questions that get any passage | 16/18 | 8/8 |
| Answerable questions that get the right passage (top 4) | 16/18 | 7/8 |
| Near questions rejected | 5/6 | 2/4 |
| Far questions rejected | 6/6 | 2/2 |

What this means:

- The cutoff is good at rejecting questions about other subjects.
- It is not reliable for near questions. On the held-out set, half of them got through. The score measures whether a passage is about the same subject, not whether it holds the answer. Claude still has to read the passage and decide.
- It also has a cost. On the tuning set, two questions with an answer were rejected: one about Wi-Fi and one about a suspicious email. A cutoff of 0.25 keeps all 18, but then only 2 of the 6 near questions are rejected.

The cutoff is 0.32 because that gave the best balance between the two groups on the tuning set. The best value was 0.324, rounded down. You can change it with `--min-score`.

### Other models

Each model was tested with its own best cutoff from the tuning set. A cutoff belongs to one model and cannot be reused for another.

| | MiniLM (used) | bge-small-en-v1.5 | snowflake-arctic-embed-xs |
| --- | --- | --- | --- |
| Cutoff | 0.32 | 0.62 | 0.72 |
| Tuning: hit rate at 1 | 15/18 | 13/18 | 10/18 |
| Tuning: right passage returned | 16/18 | 13/18 | 10/18 |
| Tuning: near questions rejected | 5/6 | 4/6 | 5/6 |
| Held-out: hit rate at 1 | 6/8 | 5/8 | 4/8 |
| Held-out: right passage returned | 7/8 | 8/8 | 4/8 |
| Held-out: near questions rejected | 2/4 | 3/4 | 3/4 |

MiniLM was chosen because it did best on the tuning set. On the held-out set, bge-small with its own cutoff did slightly better: one more right passage and one more near question rejected. These differences are one question each. The sample is too small to say which of the two is better.

Run it yourself:

```powershell
.venv\Scripts\python eval\run_eval.py
.venv\Scripts\python eval\run_eval.py --model BAAI/bge-small-en-v1.5
```

## Limits

- The model was trained for English. Other languages will work worse.
- Scanned pages have no text to read. There is no OCR. `list_documents` shows how many pages of a PDF have no text.
- A short line that is exactly the same at the top or bottom of most PDF pages is removed as a header, even if it was real content.
- Text files should be UTF-8. UTF-16 works if the file starts with a byte order mark, which Windows tools normally add. Anything else is read as Windows-1252, so files in other old encodings, such as Cyrillic or Japanese ones, turn into wrong characters without a warning.
- Tables and columns in a PDF can come out in the wrong order.
- A sentence that continues on the next PDF page is split there.
- Every search compares the question with every chunk. This is simple and exact, and fine for thousands of chunks. A very large collection would need a vector index.
- The first search in a large new folder has to index it, and Claude may stop waiting. Run `docs-search index` first.
- A document can contain text that tries to give Claude instructions. The server asks Claude to treat documents as information only, but this is not a guarantee. Use folders you trust.

## Tests

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

Most tests use a simple fake model and are fast. A few use the real model. One of them starts the real server and talks to it over stdio with the client from the official SDK.

## Licence

MIT. Copyright (c) 2026 Diogo Salvador. The embedding model is downloaded separately and has its own licence (Apache 2.0).
