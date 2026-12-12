"""Eligibility and amount rules (SPEC R1-R3, R6; CLAUDE.md rules 5-7).

Every decision cites a verified rule from data/rules/rules_candidates.json. Order per line:
missing date -> horizon -> HS conflict / invalid HS -> RoSCTL -> RoDTEP -> Drawback.
Money is Decimal throughout; nothing is rounded here (rounding happens at display).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.config import VALIDITY_HORIZON
from app.models import Citation, IncentiveComponent, IncentiveResult, LineItem, Scheme, Shipment
from app.normalise.validators import is_hs8, normalise_hs, normalise_uqc
from app.rates import RateRepository, RateRow, ValidityWindow

from ..registry import decision_rule, get

R_RODTEP_VALIDITY = decision_rule("EL-RODTEP-VALIDITY", "eligibility", "RoDTEP validity window", "RODTEP-VALIDITY")
R_RODTEP_BASIS = decision_rule("EL-RODTEP-BASIS", "eligibility", "Appendix 4R vs 4RE", "RODTEP-BASIS")
R_RODTEP_INELIGIBLE = decision_rule("EL-RODTEP-INELIGIBLE", "eligibility", "RoDTEP ineligible category",
                                    "RODTEP-INELIGIBLE")  # fmt: skip
R_RODTEP_AMOUNT = decision_rule("AMT-RODTEP", "amount", "RoDTEP amount: rate x FOB, capped", "RODTEP-AMOUNT")
R_ROSCTL_VALIDITY = decision_rule("EL-ROSCTL-VALIDITY", "eligibility", "RoSCTL validity window", "ROSCTL-VALIDITY")
R_ROSCTL_EXCLUSIVE = decision_rule("EL-ROSCTL-EXCL", "eligibility", "RoSCTL excludes RoDTEP for Ch. 61-63",
                                   "ROSCTL-EXCLUSIVE")  # fmt: skip
R_ROSCTL_AMOUNT = decision_rule("AMT-ROSCTL", "amount", "RoSCTL amount: state + central, each capped",
                                "ROSCTL-AMOUNT")  # fmt: skip
R_DBK_NA = decision_rule("EL-DBK-NA", "eligibility", "AIR drawback not applicable", "DBK-NOT-APPLICABLE")
R_DBK_AMOUNT = decision_rule("AMT-DBK", "amount", "Drawback amount: rate x FOB, capped", "DBK-AMOUNT")

ROSCTL_CHAPTERS = {"61", "62", "63"}
ROSCTL_EXCLUDED_HEADINGS = {"6308", "6309", "6310"}  # ROSCTL-EXCLUSIVE, 875GI p.156 para 3.4
HORIZON_TEXT = f"CLAUDE.md rule 6: shipping bills after {VALIDITY_HORIZON.isoformat()} need confirmed validity"


def cites(*rule_ids: str) -> list[Citation]:
    out: list[Citation] = []
    for rid in rule_ids:
        out += list(get(rid).citations)
    return out


@dataclass(frozen=True)
class LineContext:
    item: LineItem
    hs: str | None  # canonical (shipping bill) HS, normalised
    hs_candidates: frozenset[str]  # every HS value seen across documents
    rate_date: date | None
    fob: Decimal | None
    qty: Decimal | None
    uqc: str | None  # normalised to schedule UQC

    @property
    def chapters(self) -> set[str]:
        return {h[:2] for h in self.hs_candidates if h}

    @property
    def rosctl_in_scope(self) -> bool:
        return any(h[:2] in ROSCTL_CHAPTERS and h[:4] not in ROSCTL_EXCLUDED_HEADINGS for h in self.hs_candidates)


def line_context(s: Shipment, item: LineItem, rate_date: date | None) -> LineContext:
    n = item.line_no
    # Normalise the canonical HS the same way as the per-document values, so "6109.10.00" on the shipment and
    # "61091000" on a document are not reported as a conflict.
    hs = normalise_hs(item.hs_code.value)
    seen = {hs} if hs else set()
    for doc in ("invoice", "packing_list", "shipping_bill"):
        f = s.per_document.get(doc, {}).get(f"items[{n}].hs_code")
        if f is not None and f.value:
            seen.add(normalise_hs(f.value))
    return LineContext(
        item=item,
        hs=hs,
        hs_candidates=frozenset(h for h in seen if h),
        rate_date=rate_date,
        fob=item.fob_inr.value,
        qty=item.quantity.value,
        uqc=normalise_uqc(item.uqc.value),
    )


def _result(scheme: Scheme, ctx: LineContext, status: str, *reasons: str, **kw) -> IncentiveResult:
    return IncentiveResult(scheme=scheme, line_no=ctx.item.line_no, hs_code=ctx.hs, status=status,
                           reason_codes=list(reasons), fob_inr=ctx.fob, quantity=ctx.qty, **kw)  # fmt: skip


def _component(name: str, row: RateRow, ctx: LineContext) -> tuple[IncentiveComponent | None, str | None]:
    """Apply one rate row. Returns (component, problem). A cap that cannot be applied is a problem, not a guess."""
    by_rate = row.rate_pct / Decimal(100) * ctx.fob  # type: ignore[operator]
    by_cap = None
    if row.cap_per_unit is not None:
        if ctx.qty is None:
            return None, "CAP_QTY_MISSING"
        if ctx.uqc != row.uqc:
            return None, "CAP_UNIT_MISMATCH"
        by_cap = row.cap_per_unit * ctx.qty
    amount = by_rate if by_cap is None else min(by_rate, by_cap)
    binding = "rate" if by_cap is None or by_rate <= by_cap else "cap"
    return IncentiveComponent(name=name, rate_row_id=row.row_id, rate_pct=row.rate_pct, cap_per_unit=row.cap_per_unit,
                              uqc=row.uqc, amount_by_rate=by_rate, amount_by_cap=by_cap, amount=amount,
                              binding=binding, provenance=row.provenance), None  # fmt: skip


def _amount(scheme: Scheme, ctx: LineContext, rows: list[tuple[str, RateRow]], window: ValidityWindow,
            trace: list[str], citation_ids: list[str], basis: str | None = None) -> IncentiveResult:  # fmt: skip
    common = dict(basis=basis, validity_window=window.window_id, citations=cites(*citation_ids))
    if ctx.fob is None:
        return _result(scheme, ctx, "needs input", "MISSING_FOB", trace=trace + ["FOB (INR) missing"], **common)
    comps: list[IncentiveComponent] = []
    for name, row in rows:
        comp, problem = _component(name, row, ctx)
        if problem:
            by_rate = row.rate_pct / Decimal(100) * ctx.fob
            msg = (f"cap {row.cap_per_unit}/{row.uqc} in {row.row_id} cannot be applied: "
                   + ("quantity missing" if problem == "CAP_QTY_MISSING" else f"quantity is in {ctx.uqc}"))  # fmt: skip
            return _result(scheme, ctx, "needs input", problem, amount_by_rate=by_rate, warnings=[msg],
                           trace=trace + [msg, f"upper bound by rate only: {by_rate}"], **common)  # fmt: skip
        comps.append(comp)  # type: ignore[arg-type]
        trace.append(f"{row.row_id}: {row.rate_pct}% x {ctx.fob} = {comp.amount_by_rate}"  # type: ignore[union-attr]
                     + (f"; cap {row.cap_per_unit} x {ctx.qty} {row.uqc} = {comp.amount_by_cap}"  # type: ignore[union-attr]
                        if comp.amount_by_cap is not None else "; no cap")  # type: ignore[union-attr]
                     + f" -> {comp.amount} ({comp.binding} binds)")  # type: ignore[union-attr]  # fmt: skip
    total = sum((c.amount for c in comps), Decimal(0))  # type: ignore[misc]
    single = comps[0] if len(comps) == 1 else None
    return _result(
        scheme, ctx, "eligible", components=comps, amount=total,
        amount_by_rate=sum((c.amount_by_rate for c in comps), Decimal(0)),
        amount_by_cap=(sum((c.amount_by_cap for c in comps), Decimal(0))
                       if all(c.amount_by_cap is not None for c in comps) else None),
        binding=single.binding if single else "per component", trace=trace, **common,
    )  # fmt: skip


# --------------------------------------------------------------------------------------------- schemes
def rosctl(s: Shipment, ctx: LineContext, repo: RateRepository) -> tuple[IncentiveResult, bool]:
    """Returns (RoSCTL line, applies). `applies` = Ch. 61-63 with a valid RoSCTL rate (CLAUDE.md rule 5)."""
    d = ctx.rate_date
    trace = [f"Ch. {ctx.hs[:2]} is in RoSCTL scope (61/62/63 excl. 6308-6310)"]  # type: ignore[index]
    window = repo.window("RoSCTL", d)  # type: ignore[arg-type]
    if window is None:
        return _result("RoSCTL", ctx, "no rate found", "NO_VALID_WINDOW", citations=cites("EL-ROSCTL-VALIDITY"),
                       trace=trace + [f"no RoSCTL window contains {d}"]), False  # fmt: skip
    trace.append(f"window {window.window_id} ({window.provenance.notification_ref}) contains {d}")
    mapping = repo.air_item(ctx.hs, "rosctl", d)  # type: ignore[arg-type]
    if mapping is None:
        return _result("RoSCTL", ctx, "no rate found", "NO_AIR_MAPPING", validity_window=window.window_id,
                       trace=trace + [f"no AIR tariff item mapped for HS {ctx.hs}"]), False  # fmt: skip
    rows = repo.rosctl(mapping.air_item, d)  # type: ignore[arg-type]
    if not rows:
        return _result("RoSCTL", ctx, "no rate found", "NO_RATE_ROW", validity_window=window.window_id,
                       trace=trace + [f"no RoSCTL rows for AIR item {mapping.air_item}"]), False  # fmt: skip
    trace.append(f"HS {ctx.hs} -> AIR item {mapping.air_item} ({mapping.condition})")
    res = _amount("RoSCTL", ctx, [(r.basis or "rate", r) for r in rows], window, trace,
                  ["EL-ROSCTL-VALIDITY", "EL-ROSCTL-EXCL", "AMT-ROSCTL"])  # fmt: skip
    return res, True


def rodtep(s: Shipment, ctx: LineContext, repo: RateRepository, rosctl_applies: bool) -> IncentiveResult:
    d = ctx.rate_date
    if rosctl_applies:
        return _result("RoDTEP", ctx, "ineligible", "ROSCTL_EXCLUSIVE", citations=cites("EL-ROSCTL-EXCL"),
                       trace=["RoSCTL applies to this Ch. 61-63 line, in exclusion of RoDTEP"])  # fmt: skip
    reasons = []
    if s.is_reexport:
        reasons.append("REEXPORT")  # FTP 4.55(i)
    if "DFIA" in s.authorisations:
        reasons.append("DFIA_OR_SAA")  # FTP 4.55(x); 4RE covers AA/EOU/SEZ only
    if reasons:
        return _result("RoDTEP", ctx, "ineligible", *reasons, citations=cites("EL-RODTEP-INELIGIBLE"),
                       trace=[f"FTP 2023 para 4.55 excludes this export: {', '.join(reasons)}"])  # fmt: skip
    window = repo.window("RoDTEP", d)  # type: ignore[arg-type]
    if window is None:
        ws = repo.windows("RoDTEP")
        inside_span = bool(ws) and ws[0].provenance.effective_from <= d <= (ws[-1].provenance.effective_to or d)  # type: ignore[operator]
        if inside_span:
            return _result("RoDTEP", ctx, "validity must be confirmed", "VALIDITY_NOT_IN_CORPUS",
                           citations=cites("EL-RODTEP-VALIDITY"),
                           trace=[f"{d} falls between RoDTEP windows; the extension for this period is not "
                                  "in the loaded notifications"])  # fmt: skip
        return _result("RoDTEP", ctx, "no rate found", "NO_VALID_WINDOW", citations=cites("EL-RODTEP-VALIDITY"),
                       trace=[f"no RoDTEP window in the corpus contains {d}"])  # fmt: skip
    basis = "4RE" if {"AA", "EOU", "SEZ"} & set(s.authorisations) else "4R"
    trace = [f"window {window.window_id} ({window.provenance.notification_ref}) contains {d}",
             f"basis Appendix {basis} ({'AA/EOU/SEZ export' if basis == '4RE' else 'DTA export'})"]  # fmt: skip
    row = repo.rodtep(ctx.hs, basis, d)  # type: ignore[arg-type]
    if row is None:
        reason = "NO_4RE_ROW" if basis == "4RE" else "NO_RATE_ROW"
        return _result("RoDTEP", ctx, "no rate found", reason, basis=basis, validity_window=window.window_id,
                       citations=cites("EL-RODTEP-BASIS"),
                       trace=trace + [f"HS {ctx.hs} is not in Appendix {basis}; no fallback to nearby codes"])  # fmt: skip
    return _amount("RoDTEP", ctx, [("rate", row)], window, trace,
                   ["EL-RODTEP-VALIDITY", "EL-RODTEP-BASIS", "AMT-RODTEP"], basis=basis)  # fmt: skip


def drawback(s: Shipment, ctx: LineContext, repo: RateRepository) -> IncentiveResult:
    d = ctx.rate_date
    auth = set(s.authorisations)
    reasons = (["DBK_AA_DFIA"] if auth & {"AA", "DFIA"} else []) + (["DBK_EOU"] if "EOU" in auth else []) + (
        ["DBK_SEZ"] if "SEZ" in auth else [])  # fmt: skip
    if reasons:
        return _result("Drawback", ctx, "ineligible", *reasons, citations=cites("EL-DBK-NA"),
                       trace=[f"77/2023 condition 9 makes AIR drawback inapplicable: {', '.join(reasons)}"])  # fmt: skip
    if s.is_reexport:
        return _result("Drawback", ctx, "needs input", "DBK_SECTION74_NOT_IN_CORPUS",
                       trace=["Re-export of imported goods is section 74 drawback; not in the loaded corpus"])  # fmt: skip
    window = repo.window("Drawback", d)  # type: ignore[arg-type]
    if window is None:
        return _result("Drawback", ctx, "no rate found", "NO_VALID_WINDOW", trace=[f"no drawback schedule for {d}"])
    trace = [f"window {window.window_id} ({window.provenance.notification_ref}) contains {d}"]
    mapping = repo.air_item(ctx.hs, "drawback", d)  # type: ignore[arg-type]
    if mapping is None:
        return _result("Drawback", ctx, "no rate found", "NO_AIR_MAPPING", validity_window=window.window_id,
                       trace=trace + [f"no AIR tariff item mapped for HS {ctx.hs}"])  # fmt: skip
    row = repo.drawback(mapping.air_item, d)  # type: ignore[arg-type]
    if row is None:
        return _result("Drawback", ctx, "no rate found", "NO_RATE_ROW", validity_window=window.window_id,
                       trace=trace + [f"no drawback row for AIR item {mapping.air_item}"])  # fmt: skip
    trace.append(f"HS {ctx.hs} -> AIR item {mapping.air_item} ({mapping.condition}); single rate column (77/2023)")
    return _amount("Drawback", ctx, [("rate", row)], window, trace, ["EL-DBK-NA", "AMT-DBK"])


# --------------------------------------------------------------------------------------------- per line
def evaluate_line(s: Shipment, item: LineItem, rate_date: date | None, repo: RateRepository) -> list[IncentiveResult]:
    ctx = line_context(s, item, rate_date)
    schemes: list[Scheme] = (["RoSCTL"] if ctx.rosctl_in_scope else []) + ["RoDTEP", "Drawback"]

    def all_(status: str, reason: str, note: str, citations: list[Citation] | None = None) -> list[IncentiveResult]:
        return [_result(sc, ctx, status, reason, trace=[note], citations=citations or []) for sc in schemes]

    if rate_date is None:
        return all_("needs input", "MISSING_SB_DATE", "shipping bill date missing: it selects the notification")
    if rate_date > VALIDITY_HORIZON:
        return all_("validity must be confirmed", "HORIZON", HORIZON_TEXT)
    if len(ctx.hs_candidates) > 1:
        return all_("needs input", "HS_CONFLICT",
                    f"documents disagree on HS ({', '.join(sorted(ctx.hs_candidates))}); not choosing one")  # fmt: skip
    if not is_hs8(ctx.hs):
        return all_("needs input", "INVALID_HS", f"HS {ctx.hs!r} is not an 8-digit ITC-HS code")

    out: list[IncentiveResult] = []
    rosctl_applies = False
    if ctx.rosctl_in_scope:
        line, rosctl_applies = rosctl(s, ctx, repo)
        out.append(line)
    out.append(rodtep(s, ctx, repo, rosctl_applies))
    out.append(drawback(s, ctx, repo))
    return out
