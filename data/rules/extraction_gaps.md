# Extraction gaps: what the corpus cannot support

Status as of 2026-12-12. Read this alongside `rules_candidates.json`, `data/rates/*.csv` and `data/manifest.csv`.
Every gap below means **the engine must not return an amount** for the affected case (CLAUDE.md rules 2 and 7).
The owner decides whether to fill the gap by adding a document to `data/corpus/` (adding files is fine; never edit existing ones).

## Must decide before the demo

| # | Gap | Effect on the engine | Fix |
|---|---|---|---|
| G1 | **No ITC-HS schedule in the corpus.** `HTE.pdf` is DGFT's "How to Export" guide, not ITC-HS. | (a) FTP 4.55 (iii)-(v) (export duty/MEP, restricted, prohibited) cannot be checked. (b) 8-digit HS codes for Ch. 61, 62, 63 and 72 cannot be validated: Appendix 4R has no lines for those chapters, so the golden-case HS codes there are **synthetic** (labelled in `hs_air_map.csv`). | Add ITC-HS 2022 Schedule 2 (export policy) and the Customs Tariff First Schedule for in-scope chapters, or accept the synthetic labels and show "HS not validated" in the UI. |
| G2 | **RoDTEP 01.04.2026 to 30.09.2026 is not covered.** The extension in that period is DGFT Notification **74/2025-26 dated 31.03.2026** (found online, not in the corpus). | SB dates in that window: RoDTEP status `validity must be confirmed`, reason `VALIDITY_NOT_IN_CORPUS` (golden case X2). | Add 74/2025-26 to `data/corpus/RoDTEP/`, verify it, add window `RODTEP-W2` to `scheme_validity.csv`. |
| G3 | **Notification 15/2026-27 (w.e.f. 01.05.2026) changed 194 RoDTEP lines** (142 added, 50 deleted, 2 descriptions changed). The list is only on the DGFT portal. | A 4R/4RE row in `rodtep.csv` could have been deleted from 01.05.2026 and we cannot tell. The golden HS codes are ordinary lines, but this is unconfirmed. | Add the 15/2026-27 line list to the corpus and check every `rodtep.csv` row against it, or set `effective_to = 2026-04-30` on all RoDTEP rows (this makes every Oct-Dec 2026 RoDTEP case "no rate found"). |
| G4 | **No Drawback column A/B.** 77/2023 has one rate column (4) and one cap column (5). The Cenvat-based A/B split in SPEC R4 comes from pre-GST schedules. | `cenvat_itc_availed` does not change the drawback amount. Golden case T4 (SPEC: "Drawback B") uses the single column. | Drop R4 from SPEC, or keep it as an info note. Remove the `CENVAT_UNKNOWN` refusal from PLAN.md. |
| G5 | **Partly closed 2026-12-12:** Customs PN 01/2021 and 34/2021 added; CMP-CLAIM-001 restored for RoDTEP (blocker). RoSCTL is still open. *Was:* **No RoDTEP or RoSCTL claim procedure** (CBIC circulars, ICEGATE declaration rules). HBP 2023 contains no RoDTEP/RoSCTL text. | CMP-CLAIM-001 does not ship. HTE p81 says no separate application is needed to claim RoDTEP. | Add the CBIC RoDTEP circular(s) and Customs notification 76/2021 (RoDTEP) / 77/2021 (RoSCTL) if available. |
| G6 | **RoSCTL ends early if the 16th Finance Commission scheme was approved before 30.09.2026** (eGazette 271491). The corpus has no such approval. | Engine treats window ROSCTL-W3 as running to 30.09.2026. | Accept and state the assumption in the UI, or add the approval notice. |
| G7 | **Horizon.** Every scheme window in the corpus ends on 2026-12-31 (Drawback has no end date). | SB date after 2026-12-31: `validity must be confirmed` (CLAUDE.md rule 6, golden case X1). | None needed; this is the intended behaviour. |

## Narrower gaps

| # | Gap | Effect |
|---|---|---|
| G8 | RoDTEP before 01.10.2025: Appendix 4R/4RE are w.e.f. 10.10.2024 under Notification 32/2024-25, which is not in the corpus, and the window end for AA/SEZ/EOU before 35/2025 is unclear. Rates for 01.10.2024-09.10.2024 (Notification 70/2023) are not in the corpus. | No RoDTEP window before 2025-10-01. SB dates before that get `no rate found`. |
| G9 | Re-export drawback (section 74, goods imported and re-exported). 77/2023 is made under section 75 for manufactured goods. Nothing on section 74 in the corpus. | T5 drawback: `needs input`, reason `DBK_SECTION74_NOT_IN_CORPUS`. |
| G10 | HS -> AIR item mapping is a judgement on description and fibre content (77/2023 notes 13-15), not a lookup. | `hs_air_map.csv` holds only the codes the golden cases use; each row states its condition. Extraction must capture fibre content and yarn count for textiles. |
| G11 | Special Advance Authorisation variants (Drawback Table for Ch. 61/62; RoSCTL Schedules 3/4). | Out of v1; listed as `candidate` rules. |
| G12 | Drawback amendments after 33/2024 exist online (26/2025, 21/2026, 85/2026; all Chapter 71). | No effect on in-scope chapters. |
| G14 | **Closed 2026-12-12:** Notification 37/2017-CT and Circular 8/8/2017-GST added; CMP-LUT-001 restored. *Was:* **No GST LUT text.** The only LUT in the corpus is FTP 2.35, the Legal Undertaking for duty-free *imports*. Exporting without paying IGST under a GST LUT is GST law, which is not in the corpus. | CMP-LUT-001 and the LUT checklist item do not ship. T5 has no finding. |
| G15 | **No rule that one Incoterm must appear on every document.** HTE only describes the Incoterms (p23–27). | MM-INCO-001 does not ship. An Incoterm that changes the FOB is still caught by MM-FOB-001 (CIF-DEFINITION + DBK-UNIT-BASIS). |
| G16 | **IEC and GSTIN structure is not in the corpus.** FTP 2.05 says IEC is the same as PAN, but the corpus gives neither the PAN format nor the GSTIN layout or check-character algorithm. | CMP-IEC-001 and CMP-GSTIN-001 flag only a *missing* (or, for IEC, inconsistent) number. The format validators were removed from `normalise/validators.py`. |
| G13 | Source URLs: 12 of 20 manifest rows point to a publisher home page or listing page because the exact file URL was not found. Mirrors are used for 41/2026-27 and Appendix 4RE. | Provenance points at the corpus file and page, so the engine is unaffected. Replace with exact URLs when someone has them. |

## OCR notes

- Four corpus files are scanned and were OCR'd: `Notification No. 39 (English)`, `Notification+No.15+dt.+30.04.2026`, `Extension30sept26`, `Drawback_FAQs`. `41_Notification_2026_27` also has a poor text layer.
- OCR misread two handwritten numbers: "39/2024-25" came out as "31" and "41/2026-27" as "I tZOZe-Zl". Both were corrected from the page image in `manifest.csv`.
- No rate rows were taken from OCR'd text. All 21 rows in `data/rates/` come from born-digital PDFs and were also checked against page images.
