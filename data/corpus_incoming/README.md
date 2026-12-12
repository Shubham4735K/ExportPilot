# Staging: documents proposed for data/corpus/

Downloaded 2026-12-12 from official government sites. Each key quote was checked against the rendered page image.
A person moves them into `data/corpus/` (Claude may not write there, CLAUDE.md rule 9). Then Claude adds the
manifest rows, OCR copy, rule candidates and rules.

| File | Goes to | Issuer | Source URL | Restores |
|---|---|---|---|---|
| `lut1/notfctn-37-2017-central-tax.pdf` | `data/corpus/GST/` | CBEC (CBIC), Ministry of Finance: Notification No. 37/2017-Central Tax, 04.10.2017 | https://www.gstcouncil.gov.in/sites/default/files/2024-04/notfctn-37-central-tax-english.pdf | CMP-LUT-001 (gap G14) |
| `lut2/master-circular-8-8-2017-GST-lut-bond.pdf` | `data/corpus/GST/` | CBEC (CBIC) GST Policy Wing: Circular No. 8/8/2017-GST, 04.10.2017 | https://gstcouncil.gov.in/sites/default/files/2024-06/final_master_circular_lut_bond_04102017.pdf | CMP-LUT-001, LUT checklist item |
| `claim2/air_pn_01_2021.pdf` | `data/corpus/RoDTEP/` | Bengaluru Air Cargo Customs: Public Notice No. 01/2021, 04.01.2021 | https://bangalorecustoms.gov.in/wp-content/uploads/2023/12/air_pn_01_2021.pdf | CMP-CLAIM-001 for RoDTEP (gap G5) |
| `claim3/mcc_pn_34_2021.pdf` | `data/corpus/RoDTEP/` | Mangaluru Customs: Public Notice No. 34/2021, 25.10.2021 (relays Circular 23/2021-Cus, Notification 76/2021-Cus (N.T.)) | https://bangalorecustoms.gov.in/wp-content/uploads/2024/05/mcc_pn_34_2021.pdf | CMP-CLAIM-001, scheme-declaration checklist item |

Key quotes (verified on the page image):
- 37/2017-CT p1: "all registered persons who intend to supply goods or services for export without payment of integrated tax shall be eligible to furnish a Letter of Undertaking in place of a bond"
- Circular 8/8/2017-GST p3: "As LUT/Bond is a priori requirement for export"
- Bengaluru PN 01/2021 p3: "if RODTEPY is not specifically claimed in the Shipping Bill, no RoDTEP would accrue to the exporter" and "No changes in the claim will be allowed after the filing of the EGM"
- Mangaluru PN 34/2021 p2: "For availing the scheme, an exporter is to also make a declaration on the electronic shipping bill"

Not found (no official source):
- G16 GSTIN layout / check character: only third-party code and blogs describe it. No CBIC or GSTN document was found.
- G15 Incoterm consistency: no government document requires one Incoterm on every document.
- The CBIC copy of Notification 76/2021-Customs (N.T.) returned 404. The Mangaluru notice quotes it.

SHA-256:
054782e984db7fb663ccd6577e6dbf25100fc2328757df66cc28db05620b218b *claim2/air_pn_01_2021.pdf
49bbcf77412aa933820ec5f1599cf9fa6c23d34960717efafcb1cc460fe97dfb *claim3/mcc_pn_34_2021.pdf
271124b37ac7dec4ea3c0324e24451394b037f45068b9bd19f7f4b135b677764 *lut1/notfctn-37-2017-central-tax.pdf
f08359dbd6dc14b50e45137c77e16b7809fc21200b2bd7f04dc72e68c77f45f8 *lut2/master-circular-8-8-2017-GST-lut-bond.pdf
