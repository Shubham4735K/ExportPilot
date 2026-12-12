"""Unit tests for V5 explainability, grounded prompting, and post-checks (PLAN V5)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.explain import explain, verify_explanation
from app.models import EvaluationResult, IncentiveResult, Totals
from app.retrieval.models import Chunk


def _facts() -> EvaluationResult:
    return EvaluationResult(
        shipment_id="demo-t1",
        findings=[],
        incentives=[
            IncentiveResult(
                scheme="RoSCTL",
                line_no=0,
                hs_code="61091000",
                status="eligible",
                fob_inr=Decimal("1250000"),
                quantity=Decimal("5000"),
                amount=Decimal("50000.00"),
                binding="rate",
                trace=["RoSCTL applies for Ch. 61"],
            ),
            IncentiveResult(
                scheme="RoDTEP",
                line_no=0,
                hs_code="61091000",
                status="ineligible",
                reason_codes=["ROSCTL_EXCLUSIVE"],
                fob_inr=Decimal("1250000"),
                quantity=Decimal("5000"),
                amount=None,
                trace=["RoSCTL excludes RoDTEP for Ch. 61-63"],
            ),
        ],
        totals=Totals(
            RoDTEP=Decimal("0"),
            RoSCTL=Decimal("50000.00"),
            Drawback=Decimal("0"),
            total=Decimal("50000.00"),
        ),
        totals_partial=False,
        summary={"blockers": 0, "warnings": 0},
        engine_version="engine-test",
        inputs_hash="abc123",
        rate_date=date(2026, 11, 16),
        evaluated_at=datetime(2026, 12, 12, tzinfo=UTC),
    )


def _chunks() -> list[Chunk]:
    return [
        Chunk(
            id=101,
            chunk_key="rosctl:p160:001",
            source_doc="RoSCTL/Extension875GI.pdf",
            scheme="RoSCTL",
            schemes=["RoSCTL", "RoDTEP"],
            section_path="Extension875GI > RoSCTL Continuation",
            para_refs=["1"],
            page_from=160,
            page_to=160,
            score=0.042,
            text="RoSCTL applies to apparel under Chapter 61 and 62 and made-ups under Chapter 63 in exclusion of RoDTEP.",
        ),
        Chunk(
            id=102,
            chunk_key="rodtep-41:p1:000",
            source_doc="RoDTEP/41_Notification_2026_27.pdf",
            scheme="RoDTEP",
            schemes=["RoDTEP"],
            section_path="41 Notification 2026 27",
            page_from=1,
            page_to=1,
            score=0.031,
            ocr_review_required=True,
            ocr_warnings=["garbled_ocr_tokens: tZOZe"],
            text="RoDTEP Scheme shall continue up to 3l't December 2026.",
        ),
    ]


class _FakeLLM:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def generate_explanation(self, prompt: str) -> str:
        out = self._responses[min(self.calls, len(self._responses) - 1)]
        self.calls += 1
        return out


def test_postcheck_rejects_unverified_number_and_unknown_chunk_id():
    facts = _facts()
    chunks = _chunks()

    bad_num = verify_explanation(
        "RoSCTL gives INR 99999 on HS 61091000 [c:101].",
        question="Why is RoDTEP ineligible?",
        facts=facts,
        chunks=chunks,
    )
    assert not bad_num.passed
    assert "99999" in bad_num.disallowed_numbers

    bad_cite = verify_explanation(
        "RoDTEP is ineligible because RoSCTL applies [c:999].",
        question="Why is RoDTEP ineligible?",
        facts=facts,
        chunks=chunks,
    )
    assert not bad_cite.passed
    assert any("999" in v for v in bad_cite.violations)

    no_cite = verify_explanation(
        "RoDTEP is ineligible because RoSCTL applies.",
        question="Why is RoDTEP ineligible?",
        facts=facts,
        chunks=chunks,
    )
    assert not no_cite.passed


def test_explain_retries_once_then_succeeds():
    llm = _FakeLLM(
        [
            "You can claim INR 75000 under RoSCTL [c:101].",  # bad number 75000
            "RoSCTL is eligible for INR 50000 on line 0, so RoDTEP is ineligible [c:101].",  # valid!
        ]
    )
    res = explain("Why can't I claim RoDTEP?", _facts(), _chunks(), llm_client=llm)
    assert llm.calls == 2
    assert res.grounded is True
    assert res.used_fallback is False
    assert len(res.rejected_reasons) == 1
    assert [c.chunk_id for c in res.citations] == [101]


def test_explain_falls_back_to_template_after_second_postcheck_failure():
    llm = _FakeLLM(
        [
            "Hallucinated INR 77777 [c:101].",
            "Still hallucinated [c:999].",
        ]
    )
    res = explain("Why can't I claim RoDTEP?", _facts(), _chunks(), llm_client=llm)
    assert llm.calls == 2
    assert res.grounded is True
    assert res.used_fallback is True
    assert len(res.rejected_reasons) == 2
    assert "50000" in res.answer or "ROSCTL_EXCLUSIVE" in res.answer
    assert any("OCR review" in m for m in res.missing_information)


def test_explain_handles_low_rrf_and_empty_evidence():
    low_chunks = [_chunks()[0].model_copy(update={"score": 0.005})]
    res_low = explain("Why can't I claim RoDTEP?", _facts(), low_chunks)
    assert res_low.grounded is False
    assert "couldn't find" in res_low.answer.lower()
    assert res_low.citations == []

    res_empty = explain("Why can't I claim RoDTEP?", _facts(), [])
    assert res_empty.grounded is False
    assert "couldn't find" in res_empty.answer.lower()
