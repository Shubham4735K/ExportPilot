"""End-to-end AI/RAG & rules evaluation harness (PLAN V6).

Connects V1 (chunking), V2 (embeddings + hybrid retrieval), V3 (retrieval QA), V4 (citation resolver),
V5 (explainability + grounding post-checks), and the deterministic golden rules engine.

Usage:
    python scripts/eval.py
    python scripts/eval.py --report eval/report.md
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.explain import explain, verify_explanation  # noqa: E402
from app.models import Citation  # noqa: E402
from app.normalise.build import shipment_from_fixture  # noqa: E402
from app.rates import CsvRateRepository  # noqa: E402
from app.retrieval import (  # noqa: E402
    CitationResolver,
    InMemoryHybridRetriever,
    evaluate_retrieval,
    load_chunks_jsonl,
    load_eval_cases,
)
from app.rules.engine import evaluate  # noqa: E402

DEFAULT_CHUNKS = ROOT / "data" / "processed" / "chunks.jsonl"
DEFAULT_EVAL_QA = ROOT / "data" / "eval" / "retrieval_qa.jsonl"
DEFAULT_REPORT = ROOT / "eval" / "report.md"
GOLDEN_TODAY = date(2026, 12, 12)


@dataclass(frozen=True)
class ExplainEvalCase:
    case_id: str | None
    question: str
    scheme: str | None
    expected_terms: tuple[str, ...]
    expect_grounded: bool = True


EXPLAIN_CASES: tuple[ExplainEvalCase, ...] = (
    ExplainEvalCase(
        "T1", "Why can't I claim RoDTEP on this Chapter 61 T-shirt shipment?", "RoDTEP", ("RoSCTL", "ROSCTL_EXCLUSIVE")
    ),
    ExplainEvalCase(
        "T2", "Why is there a quantity mismatch finding and which scheme bound by cap?", "RoSCTL", ("MM-QTY-001", "cap")
    ),
    ExplainEvalCase(
        "T3",
        "Why did the engine ask for HS code input on this bed linen shipment?",
        None,
        ("HS_CONFLICT", "needs input"),
    ),
    ExplainEvalCase("T4", "Which schemes apply to cotton yarn under Chapter 52?", "RoDTEP", ("RoDTEP", "Drawback")),
    ExplainEvalCase("T5", "Why is RoDTEP ineligible on this re-export shipment?", "RoDTEP", ("REEXPORT", "ineligible")),
    ExplainEvalCase("E1", "How was RoDTEP calculated for these steel fasteners?", "RoDTEP", ("RoDTEP", "cap")),
    ExplainEvalCase(
        "E2",
        "Why does Advance Authorisation use Appendix 4RE for RoDTEP and exclude Drawback?",
        "RoDTEP",
        ("4RE", "DBK_AA_DFIA"),
    ),
    ExplainEvalCase("E3", "Why is there an FOB mismatch on this CIF invoice?", None, ("MM-FOB-001",)),
    ExplainEvalCase(
        "E5", "What compliance blockers were flagged on this shipment?", None, ("CMP-GSTIN-001", "CMP-AD-001")
    ),
    ExplainEvalCase(
        "X1",
        "Why did the engine return no incentive amount for a 2027 shipping bill date?",
        None,
        ("HORIZON", "validity must be confirmed"),
    ),
    ExplainEvalCase(
        "X2",
        "Why must RoDTEP validity be confirmed for a May 2026 shipping bill?",
        "RoDTEP",
        ("VALIDITY_NOT_IN_CORPUS", "validity must be confirmed"),
    ),
    ExplainEvalCase(
        None,
        "What is the GST refund procedure for software SaaS exports to Mars?",
        None,
        ("couldn't find",),
        expect_grounded=False,
    ),
)


def _eval_chunks(chunks_path: Path) -> dict:
    chunks = load_chunks_jsonl(chunks_path)
    by_type = Counter(c.chunk_type for c in chunks)
    over_500 = [c.chunk_key for c in chunks if c.n_tokens > 500]
    ocr_flagged = sorted({c.source_doc for c in chunks if c.ocr_review_required})

    # Verify no rate percentages leak into rate_table_summary chunks (CLAUDE.md rule 2)
    rate_summaries = [c for c in chunks if c.chunk_type == "rate_table_summary"]
    leaked_pct = [c.chunk_key for c in rate_summaries if "%" in c.text]
    return {
        "total_chunks": len(chunks),
        "by_type": dict(sorted(by_type.items())),
        "over_500_tokens": len(over_500),
        "ocr_flagged_docs": ocr_flagged,
        "rate_summary_pct_leaks": len(leaked_pct),
        "chunks": chunks,
    }


def _eval_citations(resolver: CitationResolver) -> dict:
    rules_data = json.loads((ROOT / "data" / "rules" / "rules_candidates.json").read_text(encoding="utf-8"))
    shortlisted = [r for r in rules_data["rules"] if r.get("status") == "shortlisted"]
    results = []
    for rule in shortlisted:
        for cite in resolver.resolve_all(rule["id"]):
            ver = resolver.verify_citation(cite)
            results.append((rule["id"], ver.valid, ver.status, ver.citation.chunk_id))

    with (ROOT / "data" / "rates" / "scheme_validity.csv").open(encoding="utf-8", newline="") as fh:
        windows = list(csv.DictReader(fh))
    for w in windows:
        for cite in resolver.resolve_all(w["window_id"]):
            ver = resolver.verify_citation(cite)
            results.append((w["window_id"], ver.valid, ver.status, ver.citation.chunk_id))

    # Negative check: fabricated citation must be rejected
    fake_ok = not resolver.verify_citation(
        Citation(key="FAKE", source="RoDTEP/DoesNotExist.pdf", page=1, quote="Fake quote")
    ).valid
    fake_quote_ok = not resolver.verify_citation(
        Citation(
            key="FAKE_Q", source="RoDTEP/41_Notification_2026_27.pdf", page=1, quote="Nonexistent fabricated text xyz"
        )
    ).valid

    verified = sum(1 for _, ok, _, _ in results if ok)
    ocr_exc = sum(1 for _, ok, st, _ in results if ok and st == "verified_ocr_exception")
    failed = [(k, st) for k, ok, st, _ in results if not ok]
    return {
        "total_checked": len(results),
        "verified": verified,
        "exact": verified - ocr_exc,
        "ocr_exceptions": ocr_exc,
        "failed": failed,
        "negative_rejection_ok": fake_ok and fake_quote_ok,
    }


def _eval_golden(repo: CsvRateRepository) -> dict:
    testset = ROOT / "data" / "testset"
    cases = sorted(p.name for p in testset.iterdir() if (p / "expected.json").exists())
    tp = fp = fn = 0
    amount_matches = 0
    for cid in cases:
        fx = json.loads((testset / cid / "shipment.json").read_text(encoding="utf-8"))
        exp = json.loads((testset / cid / "expected.json").read_text(encoding="utf-8"))
        res = evaluate(shipment_from_fixture(fx), repo, today=GOLDEN_TODAY)
        got_f = {(f.rule_id, f.severity, f.line_no if f.line_no is not None else -1) for f in res.findings}
        want_f = {
            (f["rule_id"], f["severity"], f["line_no"] if f["line_no"] is not None else -1) for f in exp["findings"]
        }
        tp += len(got_f & want_f)
        fp += len(got_f - want_f)
        fn += len(want_f - got_f)

        got_inc = {(i.scheme, i.line_no): i for i in res.incentives}
        want_inc = {(e["scheme"], e["line_no"]): e for e in exp["incentives"]}
        all_ok = set(got_inc) == set(want_inc)
        if all_ok:
            for k, w in want_inc.items():
                g = got_inc[k]
                if g.status != w["status"]:
                    all_ok = False
                elif w["status"] == "eligible" and g.amount != Decimal(w["amount"]):
                    all_ok = False
                elif w["status"] != "eligible" and g.amount is not None:
                    all_ok = False
            if res.totals.total != Decimal(exp["totals"]["total"]):
                all_ok = False
        if all_ok:
            amount_matches += 1
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    return {
        "cases": len(cases),
        "finding_recall": recall,
        "finding_precision": precision,
        "exact_amount_matches": amount_matches,
    }


def _eval_explain(retriever: InMemoryHybridRetriever, resolver: CitationResolver, repo: CsvRateRepository) -> dict:
    testset = ROOT / "data" / "testset"
    rows = []
    for ec in EXPLAIN_CASES:
        facts = None
        if ec.case_id:
            fx = json.loads((testset / ec.case_id / "shipment.json").read_text(encoding="utf-8"))
            facts = evaluate(shipment_from_fixture(fx), repo, today=GOLDEN_TODAY)
        chunks = retriever.search(ec.question, scheme=ec.scheme, k=5)
        exp_res = explain(ec.question, facts, chunks)

        if ec.expect_grounded:
            chk = verify_explanation(exp_res.answer, question=ec.question, facts=facts, chunks=chunks)
            cite_ok = bool(exp_res.citations) and all(
                resolver.verify_citation(
                    Citation(
                        key=f"c:{c.chunk_id}",
                        source=c.source_doc,
                        page=c.page_from,
                        quote=c.excerpt,
                        chunk_id=c.chunk_id,
                    )
                ).valid
                for c in exp_res.citations
            )
            grounded_ok = exp_res.grounded and chk.passed
        else:
            grounded_ok = exp_res.grounded is False
            cite_ok = exp_res.citations == []

        ans_lower = exp_res.answer.lower()
        terms_hit = sum(1 for t in ec.expected_terms if t.lower() in ans_lower)
        term_cov = terms_hit / len(ec.expected_terms)
        rows.append(
            {
                "case": ec.case_id or "OOS",
                "expect_grounded": ec.expect_grounded,
                "grounded_ok": grounded_ok,
                "citation_ok": cite_ok,
                "term_cov": term_cov,
                "n_citations": len(exp_res.citations),
            }
        )
    n = len(rows)
    return {
        "cases": n,
        "grounded_pass_rate": sum(r["grounded_ok"] for r in rows) / n,
        "citation_correctness_rate": sum(r["citation_ok"] for r in rows) / n,
        "avg_key_fact_coverage": sum(r["term_cov"] for r in rows) / n,
        "rows": rows,
    }


def _render_report(
    chunk_stats: dict,
    ret_summary,
    cite_stats: dict,
    exp_stats: dict,
    golden_stats: dict,
    embedder_name: str,
) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# ExportPilot — AI/RAG & Evaluation Report (V6)",
        "",
        f"Generated: {now}",
        f"Embedder: `{embedder_name}` (384-d)",
        "",
        "## Summary Metrics",
        "",
        "| Component | Metric | Measured Value | Target / Status |",
        "|---|---|---|---|",
        f"| V1 Chunking | Total chunks | {chunk_stats['total_chunks']} ({chunk_stats['by_type']}) | Deterministic |",
        f"| V1 Chunking | Chunks > 500 tokens | {chunk_stats['over_500_tokens']} | 0 |",
        f"| V1 Chunking | Rate leaks in summary chunks | {chunk_stats['rate_summary_pct_leaks']} | 0 |",
        f"| V1 Chunking | OCR review flagged docs | {len(chunk_stats['ocr_flagged_docs'])} | Flagged without fabrication |",
        f"| V2/V3 Retrieval | Hit@{ret_summary.k} | {ret_summary.hit_at_k:.3f} | >= 0.850 |",
        f"| V2/V3 Retrieval | Recall@{ret_summary.k} | {ret_summary.recall_at_k:.3f} | — |",
        f"| V2/V3 Retrieval | Precision@{ret_summary.k} | {ret_summary.precision_at_k:.3f} | — |",
        f"| V2/V3 Retrieval | MRR | {ret_summary.mrr:.3f} | — |",
        f"| V4 Citations | Verified rule & validity citations | {cite_stats['verified']}/{cite_stats['total_checked']} ({cite_stats['exact']} exact, {cite_stats['ocr_exceptions']} OCR-exception) | 100% |",
        f"| V4 Citations | Invalid/fake citation rejection | {'PASS' if cite_stats['negative_rejection_ok'] else 'FAIL'} | PASS |",
        f"| V5 Explainability | Numeric & citation groundedness | {exp_stats['grounded_pass_rate']:.3f} ({exp_stats['cases']} cases) | 1.000 |",
        f"| V5 Explainability | Citation correctness | {exp_stats['citation_correctness_rate']:.3f} | 1.000 |",
        f"| V5 Explainability | Key-fact coverage | {exp_stats['avg_key_fact_coverage']:.3f} | >= 0.850 |",
        f"| Golden Engine (Shubham) | Finding recall / precision | {golden_stats['finding_recall']:.3f} / {golden_stats['finding_precision']:.3f} | 1.000 / 1.000 |",
        f"| Golden Engine (Shubham) | Exact Decimal amount match | {golden_stats['exact_amount_matches']}/{golden_stats['cases']} | {golden_stats['cases']}/{golden_stats['cases']} |",
        "| Extraction (Harsh H4/H5) | Field accuracy | N/A (pending on branch) | Teammate dependency |",
        "",
        "## V1 OCR Review Flagged Documents",
        "",
        *[f"- `{doc}`" for doc in chunk_stats["ocr_flagged_docs"]],
        "",
        "## V3 Retrieval Breakdown by Scheme",
        "",
        "| Scheme | Cases | Hit@5 | Recall@5 | Precision@5 | MRR |",
        "|---|---|---|---|---|---|",
    ]
    for sc, m in ret_summary.by_scheme.items():
        lines.append(
            f"| {sc} | {int(m['count'])} | {m['hit_at_k']:.3f} | {m['recall_at_k']:.3f} | {m['precision_at_k']:.3f} | {m['mrr']:.3f} |"
        )

    misses = [c for c in ret_summary.cases if not c.hit]
    lines.extend(["", "## Retrieval Misses", ""])
    if misses:
        for m in misses:
            lines.append(f"- `{m.case_id}`: {m.question} (got: {', '.join(m.top_sources)})")
    else:
        lines.append("- None")

    lines.extend(["", "## Citation Failures", ""])
    if cite_stats["failed"]:
        for key, st in cite_stats["failed"]:
            lines.append(f"- `{key}`: `{st}`")
    else:
        lines.append("- None")

    lines.extend(
        [
            "",
            "## V5 Explainability Per-Case Results",
            "",
            "| Case | Expect Grounded | Grounded OK | Citations OK | Key-Fact Coverage | Citations |",
            "|---|---|---|---|---|---|",
        ]
    )
    for r in exp_stats["rows"]:
        lines.append(
            f"| {r['case']} | {r['expect_grounded']} | {r['grounded_ok']} | {r['citation_ok']} | "
            f"{r['term_cov']:.2f} | {r['n_citations']} |"
        )

    lines.extend(
        [
            "",
            "## Known Limitations & Teammate Dependencies",
            "",
            "- **Embedding model:** `BAAI/bge-small-en-v1.5` requires `sentence-transformers` / `fastembed` and cached model weights; in this offline Python 3.14 environment, `InMemoryHybridRetriever` automatically uses `hashed-ngram-384-fallback` (384-d) behind the same `Embedder` protocol.",
            "- **Vector database:** Docker / PostgreSQL + pgvector is not running on this machine; `PgVectorHybridRetriever` and `backend/ingest/load_chunks.py` implement the `001_init.sql` SQL path while `InMemoryHybridRetriever` runs locally.",
            "- **LLM provider (Harsh H1) & `/ask` wiring (Shubham B9):** `backend/app/llm/` is unpopulated and `POST /api/v1/ask` returns `501` until B9 wires `search` + `explain`. Evaluation uses the deterministic grounded template path; LLM post-check retry/fallback is covered in `tests/unit/explain/test_postcheck.py`.",
            "- **Document extraction (Harsh H4/H5):** Extraction accuracy is omitted (not fabricated) because H4/H5 is not yet implemented on this branch.",
            "- **Corpus OCR quality:** `RoDTEP/41_Notification_2026_27.pdf`, `RoDTEP/Notification No. 39 (English).pdf`, and `RoDTEP/Notification+No.15+dt.+30.04.2026.pdf` have OCR artifacts and are flagged `ocr_review_required=True`.",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run end-to-end ExportPilot evaluation harness (V6)")
    ap.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS)
    ap.add_argument("--eval-qa", type=Path, default=DEFAULT_EVAL_QA)
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    ap.add_argument("--k", type=int, default=5)
    args = ap.parse_args(argv)

    if not args.chunks.exists():
        print(f"ERROR: {args.chunks} not found; run python scripts/chunk_corpus.py first", file=sys.stderr)
        return 1
    if not args.eval_qa.exists():
        print(f"ERROR: {args.eval_qa} not found", file=sys.stderr)
        return 1

    chunk_stats = _eval_chunks(args.chunks)
    retriever = InMemoryHybridRetriever(chunk_stats["chunks"])
    eval_cases = load_eval_cases(args.eval_qa)
    ret_summary = evaluate_retrieval(eval_cases, retriever=retriever, k=args.k)
    resolver = CitationResolver(chunk_stats["chunks"], data_dir=ROOT / "data")
    cite_stats = _eval_citations(resolver)
    repo = CsvRateRepository(ROOT / "data" / "rates")
    golden_stats = _eval_golden(repo)
    exp_stats = _eval_explain(retriever, resolver, repo)

    report = _render_report(
        chunk_stats,
        ret_summary,
        cite_stats,
        exp_stats,
        golden_stats,
        retriever.embedder.model_name,
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report, encoding="utf-8", newline="\n")

    print("=== ExportPilot Evaluation Summary (V6) ===")
    print(
        f"Chunks          : {chunk_stats['total_chunks']} (over 500 tok: {chunk_stats['over_500_tokens']}, OCR flagged docs: {len(chunk_stats['ocr_flagged_docs'])})"
    )
    print(
        f"Retrieval Hit@{ret_summary.k} : {ret_summary.hit_at_k:.3f} | Recall@{ret_summary.k}: {ret_summary.recall_at_k:.3f} | Prec@{ret_summary.k}: {ret_summary.precision_at_k:.3f} | MRR: {ret_summary.mrr:.3f}"
    )
    print(
        f"Citations       : {cite_stats['verified']}/{cite_stats['total_checked']} verified (negative rejection: {cite_stats['negative_rejection_ok']})"
    )
    print(
        f"Explainability  : grounded={exp_stats['grounded_pass_rate']:.3f} | cite_ok={exp_stats['citation_correctness_rate']:.3f} | fact_cov={exp_stats['avg_key_fact_coverage']:.3f}"
    )
    print(
        f"Golden Engine   : findings recall={golden_stats['finding_recall']:.3f} prec={golden_stats['finding_precision']:.3f} | amounts={golden_stats['exact_amount_matches']}/{golden_stats['cases']}"
    )
    print(f"Report written  : {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
