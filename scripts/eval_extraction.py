"""Measure extraction accuracy of the real LLM on the rendered golden PDFs (PLAN H4: T1 field accuracy >= 95%).

Usage (key in .env, loaded into the shell):
    set -a; source .env; set +a; PYTHONPATH=backend .venv/bin/python scripts/eval_extraction.py T1
    ... scripts/eval_extraction.py T1 T2 T3        # several cases
Responses are cached in .llm_cache/, so a second run makes no API calls.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.extraction import SPECS, extract_document  # noqa: E402
from app.llm import build_client  # noqa: E402
from app.models import DOC_TYPES  # noqa: E402
from app.normalise.build import _per_document  # noqa: E402


def main(cases: list[str]) -> int:
    client = build_client()
    total = correct = 0
    for case in cases:
        fx = json.loads((ROOT / "data/testset" / case / "shipment.json").read_text())
        expected = _per_document(fx)
        for doc_type in DOC_TYPES:
            spec = SPECS[doc_type]
            doc = extract_document(client, ROOT / "data/testset" / case / "docs" / f"{doc_type}.pdf", doc_type)
            keys = [k for k in expected[doc_type] if k in spec.header or k.split(".", 1)[-1] in spec.item]
            if doc.status != "extracted":
                total += len(keys)
                print(f"{case}/{doc_type}: FAILED {doc.warnings}")
                continue
            bad = []
            for k in keys:
                want = expected[doc_type][k].value or None
                got = doc.fields.get(k)
                ok = got is not None and (got.value or None) == want
                total += 1
                correct += ok
                if not ok:
                    bad.append(f"{k}: got {got.value if got else None!r}, want {want!r}")
            unverified = [k for k, f in doc.fields.items() if f.value is not None and not f.verified_in_source]
            print(f"{case}/{doc_type}: {len(keys) - len(bad)}/{len(keys)} correct, {len(unverified)} unverified")
            for line in bad:
                print("   MISS", line)
    pct = 100 * correct / total if total else 0
    print(f"\nField accuracy: {correct}/{total} = {pct:.1f}%  (target >= 95%)")
    return 0 if pct >= 95 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["T1"]))
