"""Render the four synthetic export documents from a shipment.json (PLAN.md task H2).

Usage:
    python scripts/render_testset_pdfs.py data/testset/T1/shipment.json
    python scripts/render_testset_pdfs.py tests/fixtures/synth_shipment.json --out data/uploads/synth

`per_document` overrides use the dotted field paths of PLAN.md §6.3. An override replaces the
value in that document only (to plant a mismatch); `null` leaves the field out of that document.
"""

from __future__ import annotations

import argparse
import json
import textwrap
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf

PARTY = ("name", "address", "country")
EXPORTER_IDS = ("iec", "gstin", "ad_code")

# doc type -> (title, shipment-level field paths, line-item field names)
LAYOUTS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "invoice": (
        "COMMERCIAL INVOICE",
        (
            *(f"exporter.{f}" for f in (*PARTY, *EXPORTER_IDS)),
            *(f"consignee.{f}" for f in PARTY),
            "destination_country",
            "transport_mode",
            "incoterm",
            "currency",
            "invoice_value",
            "freight",
            "insurance",
            "igst_payment",
            "lut_ref",
        ),
        ("description", "hs_code", "quantity", "uqc", "unit_price", "amount"),
    ),
    "packing_list": (
        "PACKING LIST",
        (
            *(f"exporter.{f}" for f in PARTY),
            *(f"consignee.{f}" for f in PARTY),
            "destination_country",
            "transport_mode",
        ),
        (
            "description",
            "hs_code",
            "quantity",
            "uqc",
            "net_weight_kg",
            "gross_weight_kg",
        ),
    ),
    "shipping_bill": (
        "SHIPPING BILL",
        (
            "sb_number",
            "sb_date",
            *(f"exporter.{f}" for f in (*PARTY, *EXPORTER_IDS)),
            *(f"consignee.{f}" for f in PARTY),
            "destination_country",
            "transport_mode",
            "incoterm",
            "currency",
            "invoice_value",
            "freight",
            "insurance",
            "fob_inr",
            "igst_payment",
            "lut_ref",
            "schemes_declared",
        ),
        ("description", "hs_code", "quantity", "uqc", "net_weight_kg", "fob_inr"),
    ),
    "purchase_order": (
        "PURCHASE ORDER",
        (
            *(f"consignee.{f}" for f in PARTY),
            *(f"exporter.{f}" for f in PARTY),
            "destination_country",
            "incoterm",
            "currency",
            "invoice_value",
        ),
        ("description", "hs_code", "quantity", "uqc", "unit_price", "amount"),
    ),
}

BANNER = "SYNTHETIC SAMPLE - NOT A REAL DOCUMENT"
MARGIN, LINE_HEIGHT, WRAP_AT = 50, 16, 85


def _value(node: Any) -> str | None:
    """Text to print for a plain value or an ExtractedField-shaped object."""
    if isinstance(node, dict) and "value" in node:
        node = node["value"]
    if node is None or node == "" or node == []:
        return None
    if isinstance(node, list):
        return ", ".join(str(v) for v in node)
    return str(node)


def _lookup(shipment: dict[str, Any], path: str) -> Any:
    node: Any = shipment
    for part in path.split("."):
        node = (node or {}).get(part)
    return node


def document_fields(shipment: dict[str, Any], doc_type: str) -> dict[str, str]:
    """Field path -> printed text for one document, with its overrides applied."""
    _, header, item_fields = LAYOUTS[doc_type]
    nodes = {path: _lookup(shipment, path) for path in header}
    for index, item in enumerate(shipment.get("items", [])):
        for name in item_fields:
            nodes[f"items[{index}].{name}"] = item.get(name)

    overrides = (shipment.get("per_document") or {}).get(doc_type, {})
    unknown = sorted(set(overrides) - set(nodes))
    if unknown:
        raise ValueError(f"{doc_type}: unknown override field(s): {', '.join(unknown)}")
    nodes.update(overrides)

    return {
        path: text for path, node in nodes.items() if (text := _value(node)) is not None
    }


ACRONYMS = {"Ad", "Fob", "Gstin", "Hs", "Iec", "Igst", "Inr", "Kg", "Lut", "Sb", "Uqc"}


def _label(path: str) -> str:
    words = path.replace("_", " ").replace(".", " ").title().split()
    return " ".join(w.upper() if w in ACRONYMS else w for w in words)


def _lines(shipment: dict[str, Any], doc_type: str) -> list[str]:
    fields = document_fields(shipment, doc_type)
    lines = [
        f"{_label(p)}: {v}" for p, v in fields.items() if not p.startswith("items[")
    ]
    for index in range(len(shipment.get("items", []))):
        prefix = f"items[{index}]."
        lines += ["", f"Item {index + 1}"]
        lines += [
            f"{_label(p[len(prefix) :])}: {v}"
            for p, v in fields.items()
            if p.startswith(prefix)
        ]
    return lines


def render_pdf(shipment: dict[str, Any], doc_type: str) -> bytes:
    """One PDF with selectable text; the same input gives the same content."""
    title = LAYOUTS[doc_type][0]
    wrapped = [
        piece
        for line in _lines(shipment, doc_type)
        for piece in (textwrap.wrap(line, WRAP_AT, break_on_hyphens=False) or [""])
    ]
    for line in wrapped:
        if any(ord(ch) > 255 for ch in line):
            raise ValueError(
                f"{doc_type}: the built-in PDF font cannot print: {line!r}"
            )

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
    shipment = json.loads(
        shipment_path.read_text(encoding="utf-8"), parse_float=Decimal
    )
    out_dir = out_dir or shipment_path.parent / "docs"
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for doc_type in LAYOUTS:
        target = out_dir / f"{doc_type}.pdf"
        target.write_bytes(render_pdf(shipment, doc_type))
        written.append(target)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render synthetic export PDFs from shipment.json"
    )
    parser.add_argument("shipment", type=Path)
    parser.add_argument(
        "--out", type=Path, help="output folder (default: docs/ next to the input)"
    )
    args = parser.parse_args()
    for path in render_all(args.shipment, args.out):
        print(path)


if __name__ == "__main__":
    main()
