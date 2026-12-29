"""Measure retrieval and the relevance cutoff on the sample documents.

    python eval/run_eval.py                 the configured model and cutoff
    python eval/run_eval.py --model NAME    another fastembed model, with its own best cutoff

A question counts as a hit only if a returned passage comes from the right file and
contains the evidence text, so finding the right document is not enough.

The model, the chunk size and the cutoff were chosen on the "tuning" questions only. The
"held_out" questions were added in a later commit, with those three settings unchanged.
"""

import argparse
import json
import tempfile
from pathlib import Path

from docs_search_mcp.embedder import LocalEmbedder, default_embedder
from docs_search_mcp.index import DocumentIndex, Hit

ROOT = Path(__file__).parents[1]
KS = (1, 3, 5)
DEFAULT_TOP_K = 4


def rank_of_evidence(hits: list[Hit], question: dict) -> int:
    """1 for the first passage, 2 for the second, and so on."""
    for rank, hit in enumerate(hits, start=1):
        text = " ".join(hit.text.split())  # a PDF breaks lines anywhere
        if hit.source == question["source"] and question["evidence"] in text:
            return rank
    raise SystemExit(f"The evidence is in no passage, fix the question: {question}")


def score_questions(index: DocumentIndex, questions: dict, passages: int) -> None:
    """Add the measured scores and ranks to the questions."""
    for question in questions["answerable"] + questions["unanswerable"]:
        hits = index.search(question["question"], passages).hits
        question["best"] = hits[0].score
        if "evidence" in question:
            question["rank"] = rank_of_evidence(hits, question)
            question["evidence_score"] = hits[question["rank"] - 1].score


def kept(questions: list[dict], cutoff: float) -> int:
    """How many questions get at least one passage."""
    return sum(question["best"] >= cutoff for question in questions)


def best_cutoff(questions: dict) -> float:
    """The cutoff with the best average of (answerable kept, unanswerable rejected),
    tried halfway between each pair of neighbouring scores."""
    yes, no = questions["answerable"], questions["unanswerable"]
    scores = sorted({question["best"] for question in yes + no})
    return max(
        ((low + high) / 2 for low, high in zip(scores, scores[1:])),
        key=lambda cutoff: kept(yes, cutoff) / len(yes) - kept(no, cutoff) / len(no),
    )


def print_report(questions: dict, cutoffs: dict[float, str], chosen: float) -> None:
    yes, no = questions["answerable"], questions["unanswerable"]
    print(f"{len(yes)} answerable and {len(no)} unanswerable questions\n")

    print("Retrieval on answerable questions, before the cutoff")
    for k in KS:
        hits = sum(question["rank"] <= k for question in yes)
        print(f"  hit rate at {k}         {hits}/{len(yes)} ({hits / len(yes):.0%})")
    print(f"  mean reciprocal rank  {sum(1 / q['rank'] for q in yes) / len(yes):.3f}\n")

    print("Best score per question")
    for question in sorted(yes + no, key=lambda q: -q["best"]):
        if "rank" in question:
            label = f"answerable, evidence at rank {question['rank']}"
        else:
            label = f"UNANSWERABLE, {question['kind']}"
        print(f"  {question['best']:.3f}  {question['question']}  [{label}]")

    near = [question for question in no if question["kind"] == "near"]
    far = [question for question in no if question["kind"] == "far"]
    print("\nCutoff  answerable kept  near rejected  far rejected")
    for cutoff, note in sorted(cutoffs.items()):
        print(
            f"  {cutoff:.3f}  {kept(yes, cutoff):>5}/{len(yes)}"
            f"  {len(near) - kept(near, cutoff):>11}/{len(near)}"
            f"  {len(far) - kept(far, cutoff):>10}/{len(far)}   {note}"
        )

    found = sum(q["rank"] <= DEFAULT_TOP_K and q["evidence_score"] >= chosen for q in yes)
    print(f"\nEvidence returned with top_k {DEFAULT_TOP_K} and cutoff {chosen:.3f}: {found}/{len(yes)}\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--model", help="a fastembed model name")
    args = parser.parse_args()
    embedder = LocalEmbedder(args.model, min_score=-1.0) if args.model else default_embedder()
    sets = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as folder:
        # The index returns everything here. The cutoff is applied to the scores later.
        index = DocumentIndex(ROOT / "sample_docs", embedder, Path(folder), min_score=-1.0)
        report = index.sync()
        if report.problems:
            raise SystemExit(f"Could not index: {report.problems}")
        passages = sum(document.chunks for document in index.list_documents())
        for questions in sets.values():
            score_questions(index, questions, passages)

    print(f"Model: {embedder.name}")
    print(f"Index: {len(report.indexed)} files, {passages} passages\n")

    best = best_cutoff(sets["tuning"])
    chosen = best if args.model else embedder.min_score
    cutoffs = {0.2: "", 0.25: "", 0.4: ""} if not args.model else {}
    cutoffs |= {best: "best on the tuning set", chosen: "used"}
    for name, questions in sets.items():
        print(f"===== {name} =====")
        print_report(questions, cutoffs, chosen)


if __name__ == "__main__":
    main()
