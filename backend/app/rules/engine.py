"""evaluate(shipment, rates) -> EvaluationResult. Pure apart from read-only rate lookups (PLAN.md §3)."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal

from app.models import EvaluationResult, IncentiveResult, Shipment, Totals, ValidationFinding
from app.rates import RateRepository

from . import catalogue  # noqa: F401  (registers rules)
from .catalogue.compliance import claim_findings
from .catalogue.eligibility import evaluate_line
from .registry import engine_version, finding_rules

_SEVERITY_ORDER = {"blocker": 0, "warning": 1, "info": 2}
_PARTIAL = {"needs input", "no rate found", "validity must be confirmed"}


def rate_date_for(s: Shipment, today: date) -> date | None:
    """The shipping bill date selects the notification. Manual mode without a date uses today (SPEC §6.4 step 1)."""
    if s.sb_date.value is not None:
        return s.sb_date.value
    return today if s.mode_of_input == "manual" else None


def inputs_hash(s: Shipment, rate_date: date | None) -> str:
    payload = s.model_dump_json() + f"|{rate_date}|{engine_version()}"
    return hashlib.sha256(payload.encode()).hexdigest()


def evaluate(s: Shipment, rates: RateRepository, *, today: date, now: datetime | None = None) -> EvaluationResult:
    rate_date = rate_date_for(s, today)

    findings: list[ValidationFinding] = []
    if s.mode_of_input == "documents":  # cross-document and mandatory-field checks need documents
        for rule in finding_rules():
            findings += rule.fn(s)  # type: ignore[misc]

    incentives: list[IncentiveResult] = []
    for item in s.items:
        incentives += evaluate_line(s, item, rate_date, rates)

    if s.mode_of_input == "documents":
        findings += claim_findings(s, incentives)
    findings.sort(key=lambda f: _SEVERITY_ORDER[f.severity])

    sums = {"RoDTEP": Decimal(0), "RoSCTL": Decimal(0), "Drawback": Decimal(0)}
    for line in incentives:
        if line.status == "eligible" and line.amount is not None:
            sums[line.scheme] += line.amount
    totals = Totals(RoDTEP=sums["RoDTEP"], RoSCTL=sums["RoSCTL"], Drawback=sums["Drawback"],
                    total=sum(sums.values(), Decimal(0)))  # fmt: skip

    return EvaluationResult(
        shipment_id=s.id,
        findings=findings,
        incentives=incentives,
        totals=totals,
        totals_partial=any(i.status in _PARTIAL for i in incentives),
        summary={
            "blockers": sum(f.severity == "blocker" for f in findings),
            "warnings": sum(f.severity == "warning" for f in findings),
        },
        engine_version=engine_version(),
        inputs_hash=inputs_hash(s, rate_date),
        rate_date=rate_date,
        evaluated_at=now or datetime.now(UTC),
    )
