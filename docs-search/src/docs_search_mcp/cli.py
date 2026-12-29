"""Command line: serve, index, search and list."""

import argparse
import sys
from pathlib import Path

from .embedder import default_embedder
from .errors import UserError
from .index import INDEX_DIR, DocumentIndex


def score(value: str) -> float:
    number = float(value)
    if not -1 <= number <= 1:  # also false for "nan"
        raise argparse.ArgumentTypeError("must be a number from -1 to 1")
    return number


def main(argv: list[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--docs", required=True, type=Path, help="folder with the documents")
    common.add_argument("--index-dir", type=Path, default=INDEX_DIR, help="where indexes are kept")
    common.add_argument("--min-score", type=score, help="override the relevance cutoff")

    parser = argparse.ArgumentParser(prog="docs-search", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", parents=[common], help="run the MCP server over stdio")
    commands.add_parser("index", parents=[common], help="update the index and show what changed")
    commands.add_parser("list", parents=[common], help="list the documents")
    search = commands.add_parser("search", parents=[common], help="search from the terminal")
    search.add_argument("query")
    search.add_argument("--top-k", type=int, default=4, choices=range(1, 21), metavar="1-20")
    args = parser.parse_args(argv)

    try:
        run(args)
    except UserError as error:
        print(f"docs-search: {error}", file=sys.stderr)
        return 1
    return 0


def run(args: argparse.Namespace) -> None:
    index = DocumentIndex(args.docs, default_embedder(), args.index_dir, args.min_score)

    if args.command == "serve":
        from .server import build_server

        build_server(index).run()  # stdout belongs to the protocol from here on
        return

    # A Windows console may not be UTF-8. Print a "?" instead of crashing.
    sys.stdout.reconfigure(errors="replace")
    report = index.sync(verify=args.command == "index")  # problems are logged to stderr

    if args.command == "index":
        print(
            f"{len(report.indexed)} indexed, {report.unchanged} unchanged, "
            f"{len(report.removed)} removed, {len(report.problems)} with problems"
        )
    elif args.command == "list":
        for document in index.list_documents():
            note = f"  ({document.problem})" if document.problem else ""
            print(f"{document.source}  {document.chunks} passages{note}")
    else:
        result = index.search(args.query, args.top_k)
        if result.best_score is None:
            print("There are no searchable documents in the folder.")
        elif not result.hits:
            print(
                f"Nothing passed the cutoff of {index.min_score:.2f} "
                f"(best score {result.best_score:.2f})."
            )
        for hit in result.hits:
            place = f"page {hit.page}" if hit.page else f"line {hit.line}"
            print(f"[{hit.score:.3f}] {hit.source}, {place}\n{hit.text}\n")
