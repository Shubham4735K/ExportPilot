"""Evaluate retrieval quality on data/eval/retrieval_qa.jsonl (PLAN V3).

Usage:  python scripts/eval_retrieval.py
        python scripts/eval_retrieval.py --k 5 --unfiltered
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.retrieval.eval import evaluate_retrieval, load_eval_cases  # noqa: E402
from app.retrieval.search import DEFAULT_CHUNKS_PATH, InMemoryHybridRetriever  # noqa: E402

DEFAULT_EVAL_PATH = ROOT / "data" / "eval" / "retrieval_qa.jsonl"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate V2 hybrid retrieval (Hit@K, Recall@K, Precision@K, MRR)")
    ap.add_argument("--eval-file", type=Path, default=DEFAULT_EVAL_PATH)
    ap.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS_PATH)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--unfiltered", action="store_true", help="Ignore scheme filter hints during evaluation")
    ap.add_argument("--min-hit", type=float, default=0.85, help="Fail with exit 1 if Hit@K is below this")
    args = ap.parse_args(argv)

    if not args.chunks.exists():
        print(f"ERROR: {args.chunks} not found; run python scripts/chunk_corpus.py first", file=sys.stderr)
        return 1
    if not args.eval_file.exists():
        print(f"ERROR: {args.eval_file} not found", file=sys.stderr)
        return 1

    retriever = InMemoryHybridRetriever.from_jsonl(args.chunks)
    cases = load_eval_cases(args.eval_file)
    summary = evaluate_retrieval(cases, retriever=retriever, k=args.k, use_scheme_filter=not args.unfiltered)

    print(f"Embedder: {retriever.embedder.model_name} (dim={retriever.embedder.dim})")
    print(f"Cases   : {summary.total_cases} | k={summary.k} | scheme_filter={not args.unfiltered}")
    print(f"Hit@{summary.k}   : {summary.hit_at_k:.4f}")
    print(f"Recall@{summary.k}: {summary.recall_at_k:.4f}")
    print(f"Prec@{summary.k}  : {summary.precision_at_k:.4f}")
    print(f"MRR     : {summary.mrr:.4f}")
    print("\nBy scheme:")
    for sc, m in summary.by_scheme.items():
        print(
            f"  {sc:<10} n={int(m['count']):<2} hit@{summary.k}={m['hit_at_k']:.3f} "
            f"recall@{summary.k}={m['recall_at_k']:.3f} prec@{summary.k}={m['precision_at_k']:.3f} mrr={m['mrr']:.3f}"
        )
    misses = [c for c in summary.cases if not c.hit]
    if misses:
        print("\nMisses:")
        for c in misses:
            print(f"  - {c.case_id}: {c.question} -> got {c.top_sources}")
    return 0 if summary.hit_at_k >= args.min_hit else 1


if __name__ == "__main__":
    sys.exit(main())
