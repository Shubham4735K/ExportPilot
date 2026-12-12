"""Render the four synthetic export documents for golden test cases (PLAN.md task H2).

Usage:
    python scripts/render_testset_pdfs.py data/testset/*/shipment.json
    python scripts/render_testset_pdfs.py data/testset/T1/shipment.json --out data/uploads/T1

The values on each document come from `app.normalise.build`, the same code the golden tests use, so
`per_document` overrides (planted defects) appear on that document only. Format: data/testset/README.md.
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path
from typing import Any

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.normalise.build import _per_document  # noqa: E402

TITLES = {
    "invoice": "COMMERCIAL INVOICE",
    "packing_list": "PACKING LIST",
    "shipping_bill": "SHIPPING BILL",
    "purchase_order": "PURCHASE ORDER",
}

BANNER = "SYNTHETIC SAMPLE - NOT A REAL DOCUMENT"
MARGIN, LINE_HEIGHT, WRAP_AT = 50, 16, 85


def document_fields(shipment: dict[str, Any], doc_type: str) -> dict[str, str]:
    """Field path (PLAN.md 6.3) -> printed text for one document, with its overrides applied."""
    fields = {path: field.value for path, field in _per_document(shipment)[doc_type].items()}
    # An override the team's field list does not know would be a typo in the test case.
    known = _per_document({**shipment, "per_document": {}})[doc_type]
    unknown = sorted(set((shipment.get("per_document") or {}).get(doc_type, {})) - set(known))
    if unknown:
        raise ValueError(f"{doc_type}: unknown override field(s): {', '.join(unknown)}")

    # Printed for realism; the team's per-document field list does not include addresses.
    for party in ("exporter", "consignee"):
        fields[f"{party}.address"] = shipment[party].get("address")
    fields["destination_country"] = shipment.get("destination_country")

    return {path: str(value) for path, value in fields.items() if value not in (None, "")}


ACRONYMS = {"Ad", "Fc", "Fob", "Gstin", "Hs", "Iec", "Igst", "Inr", "Kg", "Lut", "Sb", "Uqc"}


def _label(path: str) -> str:
    words = path.replace("_", " ").replace(".", " ").title().split()
    return " ".join(w.upper() if w in ACRONYMS else w for w in words)


def _lines(shipment: dict[str, Any], doc_type: str) -> list[str]:
    fields = document_fields(shipment, doc_type)
    # Header values grouped by party, then everything else.
    order = ("sb_", "exporter.", "consignee.", "")
    fields = dict(sorted(fields.items(), key=lambda kv: next(i for i, p in enumerate(order) if kv[0].startswith(p))))
    lines = [f"{_label(p)}: {v}" for p, v in fields.items() if not p.startswith("items[")]
    for index in range(len(shipment.get("items", []))):
        prefix = f"items[{index}]."
        lines += ["", f"Item {index + 1}"]
        lines += [f"{_label(p[len(prefix) :])}: {v}" for p, v in fields.items() if p.startswith(prefix)]
    return lines


def render_pdf(shipment: dict[str, Any], doc_type: str) -> bytes:
    """One PDF with selectable text; the same input gives the same content."""
    title = TITLES[doc_type]
    wrapped = [
        piece
        for line in _lines(shipment, doc_type)
        for piece in (textwrap.wrap(line, WRAP_AT, break_on_hyphens=False) or [""])
    ]
    for line in wrapped:
        if any(ord(ch) > 255 for ch in line):
            raise ValueError(f"{doc_type}: the built-in PDF font cannot print: {line!r}")

    pdf = pymupdf.open()
    page, y = None, 0.0
    for line in wrapped:
        if page is None or y > page.rect.height - MARGIN:
            page = pdf.new_page()
            page.insert_text((MARGIN, MARGIN), BANNER, fontsize=10, color=(0.8, 0, 0))
            page.insert_text((MARGIN, MARGIN + 26), title, fontsize=16, fontname="hebo")
            y = MARGIN + 54
        if line:
            page.insert_text((MARGIN, y), line, fontsize=10)
        y += LINE_HEIGHT
    pdf.set_metadata({})
    data = pdf.tobytes(deflate=True, no_new_id=True)
    pdf.close()
    return data


def render_all(shipment_path: Path, out_dir: Path | None = None) -> list[Path]:
    shipment = json.loads(shipment_path.read_text(encoding="utf-8"))
    out_dir = out_dir or shipment_path.parent / "docs"
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for doc_type in TITLES:
        target = out_dir / f"{doc_type}.pdf"
        target.write_bytes(render_pdf(shipment, doc_type))
        written.append(target)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Render synthetic export PDFs from shipment.json files")
    parser.add_argument("shipments", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, help="output folder, for one input (default: docs/ next to it)")
    args = parser.parse_args()
    if args.out and len(args.shipments) > 1:
        parser.error("--out works with a single shipment.json")
    for shipment_path in args.shipments:
        for path in render_all(shipment_path, args.out):
            print(path)


if __name__ == "__main__":
    main()
