"""Build the golden test set in data/testset/ from the case table below.

Each case carries its expected amounts as literal strings, worked out by hand from data/rates/*.csv.
The script recomputes every amount from the CSV rows and stops if the two disagree, so a typo in either
the CSV or the case table cannot slip into expected.json.

All parties, GSTINs, IECs, prices and quantities are SYNTHETIC. HS codes are either corpus codes
(present in Appendix 4R) or synthetic, as labelled in data/rates/hs_air_map.csv.

Usage:  python scripts/build_golden.py          (rewrites data/testset/<case>/{shipment,expected}.json)
"""

from __future__ import annotations

import copy
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RATES = ROOT / "data" / "rates"
OUT = ROOT / "data" / "testset"
HORIZON = "2026-12-31"

# Shipping-bill unit -> schedule UQC. Mirrors what normalise/ must do; only aliases the cases use.
UQC_ALIAS = {"PCS": "Piece", "KGS": "Kg", "MTR": "m", "SQM": "m2", "NOS": "u"}


def load(name: str, key: str) -> dict[str, dict[str, str]]:
    with (RATES / name).open(encoding="utf-8", newline="") as fh:
        return {r[key]: r for r in csv.DictReader(fh)}


RODTEP = load("rodtep.csv", "row_id")
ROSCTL = load("rosctl.csv", "row_id")
DBK = load("drawback.csv", "row_id")


def gstin(state: str, pan: str) -> str:
    """Synthetic GSTIN with a valid check character (standard GSTIN mod-36 checksum)."""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    body = f"{state}{pan}1Z"
    total = 0
    for i, ch in enumerate(body):
        q, r = divmod(chars.index(ch) * (2 if i % 2 else 1), 36)
        total += q + r
    return body + chars[(36 - total % 36) % 36]


def calc(row: dict[str, str], fob: Decimal, qty: Decimal, sb_uqc: str) -> dict[str, str | None]:
    by_rate = Decimal(row["rate_pct"]) / 100 * fob
    by_cap = None
    if row["cap_per_unit"]:
        if UQC_ALIAS[sb_uqc] != row["uqc"]:
            raise SystemExit(f"{row['row_id']}: cap unit {row['uqc']} vs SB unit {sb_uqc}; cases must avoid this")
        by_cap = Decimal(row["cap_per_unit"]) * qty
    amount = by_rate if by_cap is None else min(by_rate, by_cap)
    binding = "rate" if by_cap is None or by_rate <= by_cap else "cap"
    worked = f"{row['rate_pct']}% x {fob} = {by_rate}"
    if by_cap is not None:
        worked += f"; cap {row['cap_per_unit']} x {qty} {row['uqc']} = {by_cap}; min -> {amount} ({binding} binds)"
    else:
        worked += "; no cap in schedule"
    return {
        "rate_row_id": row["row_id"],
        "rate_pct": row["rate_pct"],
        "cap_per_unit": row["cap_per_unit"] or None,
        "uqc": row["uqc"] or None,
        "amount_by_rate": str(by_rate),
        "amount_by_cap": None if by_cap is None else str(by_cap),
        "amount": str(amount),
        "binding": binding,
        "worked": worked,
    }


def same(a: str, b: str) -> bool:
    return Decimal(a) == Decimal(b)


# ----------------------------------------------------------------------------------------------
# Base shipment pieces (synthetic)
# ----------------------------------------------------------------------------------------------
TEXTILE_EXPORTER = {
    "name": "Kaveri Knit Exports Pvt Ltd",
    "address": "14 Avinashi Road, Tiruppur, Tamil Nadu 641602",
    "iec": "AAACK4321M",
    "gstin": gstin("33", "AAACK4321M"),
    "ad_code": "6390005",
}
ENGG_EXPORTER = {
    "name": "Rajkot Precision Engineering LLP",
    "address": "Plot 22, GIDC Metoda, Rajkot, Gujarat 360021",
    "iec": "AAPFR8765K",
    "gstin": gstin("24", "AAPFR8765K"),
    "ad_code": "0280014",
}


def base(case_id, label, family, exporter, consignee, country, sb_date, items, **kw):
    s = {
        "case_id": case_id,
        "synthetic": True,
        "label": label,
        "family": family,
        "transport_mode": "sea",
        "destination_country": country,
        "incoterm": "FOB",
        "currency": "USD",
        "sb_number": f"SB{case_id}0001",
        "sb_date": sb_date,
        "exporter": exporter,
        "consignee": {"name": consignee[0], "address": consignee[1], "country": country},
        "igst_payment": "LUT",
        "lut_ref": f"AD330000{case_id}LUT",
        "schemes_declared": [],
        "authorisations": [],
        "cenvat_itc_availed": None,
        "is_reexport": False,
        "freight_fc": "0",
        "insurance_fc": "0",
        "items": items,
        "per_document": {"invoice": {}, "packing_list": {}, "shipping_bill": {}, "purchase_order": {}},
    }
    s.update(kw)
    return s


def item(hs, desc, qty, uqc, unit_price, fob_inr, net, gross, **extra):
    amount = str(Decimal(qty) * Decimal(unit_price))
    d = {
        "line_no": 0,
        "hs_code": hs,
        "description": desc,
        "quantity": qty,
        "uqc": uqc,
        "unit_price_fc": unit_price,
        "amount_fc": amount,
        "fob_inr": fob_inr,
        "net_weight_kg": net,
        "gross_weight_kg": gross,
    }
    d.update(extra)
    return d


# ----------------------------------------------------------------------------------------------
# Cases: shipment + expected (findings, incentive lines with hand-worked amounts)
# ----------------------------------------------------------------------------------------------
def eligible(scheme, basis, hand, rows, reason_codes=()):
    return {
        "scheme": scheme,
        "basis": basis,
        "status": "eligible",
        "rows": rows,
        "hand_amount": hand,
        "reason_codes": list(reason_codes),
    }


def refused(scheme, status, *reasons):
    return {"scheme": scheme, "basis": None, "status": status, "reason_codes": list(reasons)}


CASES = []

# T1: hero. Ch. 61 cotton T-shirts, clean. RoSCTL (state + central) + Drawback; RoDTEP excluded.
t1_items = [
    item(
        "61091000",
        "Men's T-shirts, 100% cotton knitted",
        "5000",
        "PCS",
        "3.00",
        "1250000",
        "1050",
        "1180",
        fibre="cotton 100%",
    )
]
CASES.append(
    {
        "shipment": base(
            "T1",
            "Cotton knitted T-shirts to Germany",
            "textile",
            TEXTILE_EXPORTER,
            ("Nordwind Textilhandel GmbH", "Speicherstrasse 8, 20457 Hamburg"),
            "DE",
            "2026-11-16",
            t1_items,
            schemes_declared=["RoSCTL", "Drawback"],
        ),
        "findings": [],
        "lines": [
            [
                eligible(
                    "RoSCTL", None, {"RS1-610901": "36250.00", "RS2-610901": "25000.00"}, ["RS1-610901", "RS2-610901"]
                ),
                refused("RoDTEP", "ineligible", "ROSCTL_EXCLUSIVE"),
                eligible("Drawback", None, {"DBK-610901": "38750.0"}, ["DBK-610901"]),
            ]
        ],
    }
)

# T2: Ch. 62 cotton shirts. Invoice qty 3000 vs packing list 2900 (blocker). RoSCTL caps bind; DBK cap binds.
t2 = base(
    "T2",
    "Cotton shirts to UK, qty mismatch",
    "textile",
    TEXTILE_EXPORTER,
    ("Harbour Lane Apparel Ltd", "41 Dock Street, Leeds LS10 1JF"),
    "GB",
    "2026-11-18",
    [
        item(
            "62052000",
            "Men's woven shirts, 100% cotton",
            "3000",
            "PCS",
            "14.50",
            "3600000",
            "780",
            "860",
            fibre="cotton 100%",
        )
    ],
    schemes_declared=["RoSCTL", "Drawback"],
)
t2["per_document"]["packing_list"] = {"items[0].quantity": "2900"}
CASES.append(
    {
        "shipment": t2,
        "findings": [{"rule_id": "MM-QTY-001", "severity": "blocker", "line_no": 0}],
        "lines": [
            [
                eligible(
                    "RoSCTL", None, {"RS1-620501": "112200.0", "RS2-620501": "76500.0"}, ["RS1-620501", "RS2-620501"]
                ),
                refused("RoDTEP", "ineligible", "ROSCTL_EXCLUSIVE"),
                eligible("Drawback", None, {"DBK-620501": "78900.0"}, ["DBK-620501"]),
            ]
        ],
        "note": "Amounts use the shipping-bill quantity (3000); the mismatch is still a blocker.",
    }
)

# T3: Ch. 63 bed linen. HS 6-digit equal, 8-digit differs invoice vs SB. Engine must not pick one.
t3 = base(
    "T3",
    "Cotton bed linen to US, HS conflict",
    "textile",
    TEXTILE_EXPORTER,
    ("Cedar & Loom Home Inc", "220 Fulton Ave, Charlotte NC 28202"),
    "US",
    "2026-11-20",
    [
        item(
            "63022100",
            "Printed bed sheets, 100% cotton",
            "1200",
            "KGS",
            "9.50",
            "900000",
            "1200",
            "1290",
            fibre="cotton 100%",
        )
    ],
    schemes_declared=["RoSCTL", "Drawback"],
)
t3["per_document"]["shipping_bill"] = {"items[0].hs_code": "63022190"}
CASES.append(
    {
        "shipment": t3,
        "findings": [{"rule_id": "MM-HS-001", "severity": "blocker", "line_no": 0}],
        "lines": [
            [
                refused("RoSCTL", "needs input", "HS_CONFLICT"),
                refused("RoDTEP", "needs input", "HS_CONFLICT"),
                refused("Drawback", "needs input", "HS_CONFLICT"),
            ]
        ],
        "note": "63022190 is synthetic. With the HS codes in conflict the engine asks the user instead of choosing.",
    }
)

# T4: Ch. 52 grey cotton yarn (30s Ne). RoDTEP 4R (not RoSCTL); Drawback single column (no 'B' in 77/2023).
t4_items = [
    item(
        "52051110",
        "Grey cotton yarn 30s Ne, single, uncombed",
        "10000",
        "KGS",
        "3.40",
        "2800000",
        "10000",
        "10350",
        fibre="cotton 100%",
        yarn_count_ne="30",
    )
]
t4 = base(
    "T4",
    "Grey cotton yarn to Bangladesh",
    "textile",
    TEXTILE_EXPORTER,
    ("Meghna Spinning & Weaving Ltd", "Plot 9, Tongi I/A, Gazipur 1710"),
    "BD",
    "2026-11-20",
    t4_items,
    schemes_declared=["RoDTEP", "Drawback"],
    cenvat_itc_availed=True,
)
CASES.append(
    {
        "shipment": t4,
        "findings": [],
        "lines": [
            [
                eligible("RoDTEP", "4R", {"4R-5396": "95200.0"}, ["4R-5396"]),
                eligible("Drawback", None, {"DBK-520501": "56000.0"}, ["DBK-520501"]),
            ]
        ],
        "note": "cenvat_itc_availed=true does not change Drawback: 77/2023 has a single rate column (extraction_gaps G4).",
    }
)

# T5: Ch. 54 fabric, re-export of imported goods; no LUT and no IGST payment declared -> CMP-LUT-001
# (Notification 37/2017-Central Tax, Circular 8/8/2017-GST: LUT/bond is an a priori requirement for export).
t5 = base(
    "T5",
    "Re-export of polyester shirting to UAE, no LUT/IGST",
    "textile",
    TEXTILE_EXPORTER,
    ("Al Noor Fabrics Trading LLC", "Warehouse 12, Al Qusais, Dubai"),
    "AE",
    "2026-11-25",
    [
        item(
            "54075210",
            "Polyester shirting fabric (imported, re-exported as is)",
            "8000",
            "SQM",
            "0.95",
            "640000",
            "1450",
            "1530",
        )
    ],
    schemes_declared=["RoDTEP", "Drawback"],
    is_reexport=True,
    igst_payment=None,
    lut_ref=None,
)
CASES.append(
    {
        "shipment": t5,
        "findings": [{"rule_id": "CMP-LUT-001", "severity": "blocker", "line_no": None}],
        "lines": [
            [
                refused("RoDTEP", "ineligible", "REEXPORT"),
                refused("Drawback", "needs input", "DBK_SECTION74_NOT_IN_CORPUS"),
            ]
        ],
    }
)

# E1: Ch. 73 rail fastening material. RoDTEP per-kg cap binds; Drawback heading 7302 (no cap).
CASES.append(
    {
        "shipment": base(
            "E1",
            "Rail fastening material to Kenya",
            "engineering",
            ENGG_EXPORTER,
            ("Savanna Rail Supplies Ltd", "Enterprise Road, Industrial Area, Nairobi"),
            "KE",
            "2026-11-12",
            [
                item(
                    "73029010",
                    "Steel rail clips and fastening sets",
                    "20000",
                    "KGS",
                    "3.60",
                    "6000000",
                    "20000",
                    "20600",
                )
            ],
            schemes_declared=["RoDTEP", "Drawback"],
        ),
        "findings": [],
        "lines": [
            [
                eligible("RoDTEP", "4R", {"4R-7188": "72000.0"}, ["4R-7188"]),
                eligible("Drawback", None, {"DBK-7302": "90000.0"}, ["DBK-7302"]),
            ]
        ],
    }
)

# E2: Ch. 84 water pumps exported against Advance Authorisation -> 4RE; Drawback not applicable.
CASES.append(
    {
        "shipment": base(
            "E2",
            "Water pumps under Advance Authorisation to Saudi Arabia",
            "engineering",
            ENGG_EXPORTER,
            ("Gulf Water Systems Co", "2nd Industrial City, Dammam 34332"),
            "SA",
            "2026-11-26",
            [item("84137010", "Centrifugal water pumps, 7.5 kW", "40", "NOS", "960", "3200000", "2600", "2900")],
            schemes_declared=["RoDTEP"],
            authorisations=["AA"],
        ),
        "findings": [],
        "lines": [
            [
                eligible("RoDTEP", "4RE", {"4RE-8075": "16000.0"}, ["4RE-8075"]),
                refused("Drawback", "ineligible", "DBK_AA_DFIA"),
            ]
        ],
    }
)

# E3: Ch. 85 cables. CIF invoice; SB FOB equals invoice value with no freight/insurance deduction.
e3 = base(
    "E3",
    "Insulated cables to Sri Lanka, CIF/FOB not reconciled",
    "engineering",
    ENGG_EXPORTER,
    ("Lanka Power Distributors (Pvt) Ltd", "88 Baseline Road, Colombo 09"),
    "LK",
    "2026-11-10",
    [item("85444999", "PVC insulated copper power cable", "12500", "MTR", "4.00", "4200000", "5600", "6100")],
    incoterm="CIF",
    freight_fc="2000",
    insurance_fc="500",
    schemes_declared=["RoDTEP", "Drawback"],
)
e3["per_document"]["shipping_bill"] = {"fob_fc": "50000.00"}
CASES.append(
    {
        "shipment": e3,
        "findings": [{"rule_id": "MM-FOB-001", "severity": "blocker", "line_no": None}],
        "lines": [
            [
                eligible("RoDTEP", "4R", {"4R-9621": "29400.0"}, ["4R-9621"]),
                eligible("Drawback", None, {"DBK-854499": "71400.0"}, ["DBK-854499"]),
            ]
        ],
        "note": "Expected SB FOB = 50000 - 2000 - 500 = 47500 USD. Amounts are computed on the SB FOB (INR) as declared; "
        "the blocker tells the user it is overstated.",
    }
)

# E4: Ch. 72 alloy steel bars. No Chapter 72 lines in Appendix 4R -> RoDTEP 'no rate found'.
CASES.append(
    {
        "shipment": base(
            "E4",
            "Alloy steel bars to Vietnam (no RoDTEP line)",
            "engineering",
            ENGG_EXPORTER,
            ("Saigon Steel Trading JSC", "Lot C3, Hiep Phuoc IP, Ho Chi Minh City"),
            "VN",
            "2026-11-05",
            [
                item(
                    "72287010",
                    "Hot-rolled alloy steel bars, round",
                    "50000",
                    "KGS",
                    "1.32",
                    "5500000",
                    "50000",
                    "50400",
                )
            ],
            schemes_declared=["RoDTEP", "Drawback"],
        ),
        "findings": [],
        "lines": [
            [
                refused("RoDTEP", "no rate found", "NO_RATE_ROW"),
                eligible("Drawback", None, {"DBK-722899": "82500.0"}, ["DBK-722899"]),
            ]
        ],
        "note": "72287010 is synthetic. SPEC asked for an older-notification case; the corpus has no older RoDTEP "
        "schedule, so E4 tests CLAUDE.md rule 7 (no nearby-code fallback) instead.",
    }
)

# E5: Ch. 84 industrial valves. Consignee mismatch, GSTIN missing, AD code missing (warning: the corpus only says
# the AD code 'may be noted'). GSTIN format/checksum is not checked: not in the corpus (extraction_gaps G16).
e5_exporter = dict(ENGG_EXPORTER)
e5_exporter["gstin"] = None
e5_exporter["ad_code"] = None
e5 = base(
    "E5",
    "Industrial valves to Sweden, three compliance defects",
    "engineering",
    e5_exporter,
    ("Nordic Valve Systems AB", "Industrigatan 4, 211 24 Malmo"),
    "SE",
    "2026-11-28",
    [item("84818030", "Cast steel gate valves, industrial, DN100", "2500", "KGS", "7.20", "1500000", "2500", "2750")],
    schemes_declared=["RoDTEP", "Drawback"],
)
e5["per_document"]["shipping_bill"] = {"consignee.name": "Nordic Flow Systems AB"}
CASES.append(
    {
        "shipment": e5,
        "findings": [
            {"rule_id": "MM-CONS-001", "severity": "blocker", "line_no": None},
            {"rule_id": "CMP-GSTIN-001", "severity": "blocker", "line_no": None},
            {"rule_id": "CMP-AD-001", "severity": "warning", "line_no": None},
        ],
        "lines": [
            [
                eligible("RoDTEP", "4R", {"4R-8976": "13500.0"}, ["4R-8976"]),
                eligible("Drawback", None, {"DBK-848199": "22500.0"}, ["DBK-848199"]),
            ]
        ],
    }
)

# X1: T1 with SB date after the horizon -> every scheme 'validity must be confirmed', no lookup.
x1 = copy.deepcopy(CASES[0]["shipment"])
x1.update(case_id="X1", label="T1 with SB date after 2026-12-31 (horizon)", sb_date="2027-01-05", sb_number="SBX10001")
CASES.append(
    {
        "shipment": x1,
        "findings": [],
        "lines": [
            [
                refused("RoSCTL", "validity must be confirmed", "HORIZON"),
                refused("RoDTEP", "validity must be confirmed", "HORIZON"),
                refused("Drawback", "validity must be confirmed", "HORIZON"),
            ]
        ],
    }
)

# X2: T4 with SB date in the RoDTEP window not covered by the corpus (2026-04-01..2026-09-30).
x2 = copy.deepcopy(t4)
x2.update(case_id="X2", label="T4 with SB date in the RoDTEP validity gap", sb_date="2026-06-15", sb_number="SBX20001")
CASES.append(
    {
        "shipment": x2,
        "findings": [],
        "lines": [
            [
                refused("RoDTEP", "validity must be confirmed", "VALIDITY_NOT_IN_CORPUS"),
                eligible("Drawback", None, {"DBK-520501": "56000.0"}, ["DBK-520501"]),
            ]
        ],
        "note": "Notification 74/2025-26 (RoDTEP to 30.09.2026) exists but is not in the corpus (extraction_gaps G2).",
    }
)

# X3: T1 on the horizon date itself (boundary: still computed).
x3 = copy.deepcopy(CASES[0]["shipment"])
x3.update(
    case_id="X3", label="T1 on 2026-12-31 (horizon boundary, still computed)", sb_date=HORIZON, sb_number="SBX30001"
)
CASES.append({"shipment": x3, "findings": [], "lines": copy.deepcopy(CASES[0]["lines"])})


# ----------------------------------------------------------------------------------------------
def build_expected(case: dict) -> dict:
    s = case["shipment"]
    lines_out = []
    totals = {"RoDTEP": Decimal(0), "RoSCTL": Decimal(0), "Drawback": Decimal(0)}
    partial = False
    tables = {"RoDTEP": RODTEP, "RoSCTL": ROSCTL, "Drawback": DBK}
    for line_no, line in enumerate(case["lines"]):
        it = s["items"][line_no]
        fob, qty = Decimal(it["fob_inr"]), Decimal(it["quantity"])
        for spec in line:
            out = {
                "scheme": spec["scheme"],
                "line_no": line_no,
                "hs_code": it["hs_code"],
                "status": spec["status"],
                "basis": spec["basis"],
                "reason_codes": spec["reason_codes"],
            }
            if spec["status"] != "eligible":
                out["amount"] = None
                # "ineligible" is a final answer; the other refusals mean an amount may exist but we cannot give it.
                partial = partial or spec["status"] != "ineligible"
                lines_out.append(out)
                continue
            comps = [calc(tables[spec["scheme"]][rid], fob, qty, it["uqc"]) for rid in spec["rows"]]
            for c in comps:
                hand = spec["hand_amount"][c["rate_row_id"]]
                if not same(hand, c["amount"]):
                    raise SystemExit(f"{s['case_id']} {c['rate_row_id']}: hand {hand} != computed {c['amount']}")
            amount = sum((Decimal(c["amount"]) for c in comps), Decimal(0))
            out.update(
                components=comps,
                amount=str(amount),
                binding=comps[0]["binding"] if len(comps) == 1 else "per component",
            )
            totals[spec["scheme"]] += amount
            lines_out.append(out)
    totals_s = {k: str(v) for k, v in totals.items()}
    totals_s["total"] = str(sum(totals.values(), Decimal(0)))
    return {
        "case_id": s["case_id"],
        "synthetic": True,
        "sb_date": s["sb_date"],
        "findings": case["findings"],
        "incentives": lines_out,
        "totals": totals_s,
        "totals_partial": partial,
        "note": case.get("note"),
        "hand_checked_by": "claude-opus-5-5 (worked by hand, re-derived by scripts/build_golden.py)",
        "countersigned_by": None,
        "generated_on": "2026-12-12",
    }


def main() -> int:
    for case in CASES:
        cid = case["shipment"]["case_id"]
        d = OUT / cid
        d.mkdir(parents=True, exist_ok=True)
        (d / "shipment.json").write_text(
            json.dumps(case["shipment"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        exp = build_expected(case)
        (d / "expected.json").write_text(json.dumps(exp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(
            f"{cid}: {len(exp['findings'])} findings, total {exp['totals']['total']}"
            + (" (partial)" if exp["totals_partial"] else "")
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
