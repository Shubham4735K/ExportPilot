"""A rule ships only with complete provenance pointing at a corpus file (CLAUDE.md rule 4)."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.models import Citation, Provenance, Rule
from app.rules import engine  # noqa: F401  (registers the catalogue)
from app.rules.registry import (
    RuleRegistrationError,
    all_rules,
    corpus_rule,
    engine_version,
    register,
)

MANIFEST_FILES: set[str] = set()


def _prov(source: str) -> Provenance:
    return Provenance(source=source, page=1, effective_from=date(2023, 4, 1), effective_to=None,
                      verified_by="tester", verified_on=date(2026, 12, 12))  # fmt: skip


def _cite(source: str) -> tuple[Citation, ...]:
    return (Citation(key="X", source=source, page=1, quote="synthetic quote"),)


def test_provenance_requires_all_six_fields():
    with pytest.raises(ValidationError):
        Provenance(source="x.pdf", page=1, effective_from=date(2024, 1, 1), effective_to=None, verified_by="")
    with pytest.raises(ValidationError):
        Provenance(source="", page=1, effective_from=date(2024, 1, 1), effective_to=None, verified_by="a",
                   verified_on=date(2026, 1, 1))  # fmt: skip


def test_rule_without_provenance_is_rejected():
    with pytest.raises(ValidationError):
        Rule(id="X-1", area="mismatch", severity="blocker", title="t", version="1")  # type: ignore[call-arg]


@pytest.mark.parametrize("source", ["SPEC.md", "CLAUDE.md", "PLAN.md", "data/corpus/RoDTEP/not-there.pdf"])
def test_non_corpus_source_is_rejected(source):
    meta = Rule(id=f"T-{source}", area="mismatch", severity="blocker", title="t", version="1", provenance=_prov(source))
    with pytest.raises(RuleRegistrationError, match="not a corpus file"):
        register(meta, citations=_cite(source))


def test_non_corpus_citation_is_rejected():
    good = "Duty Drawback/csnt77-2023.pdf"
    meta = Rule(id="T-CITE", area="mismatch", severity="blocker", title="t", version="1", provenance=_prov(good))
    with pytest.raises(RuleRegistrationError, match="not a corpus file"):
        register(meta, citations=_cite(good) + _cite("SPEC.md"))


def test_rule_without_citations_is_rejected():
    meta = Rule(id="T-NOCITE", area="compliance", severity="blocker", title="t", version="1",
                provenance=_prov("Duty Drawback/csnt77-2023.pdf"))  # fmt: skip
    with pytest.raises(RuleRegistrationError, match="cite"):
        register(meta)


@pytest.mark.parametrize("candidate", ["MM-INCOTERM", "DBK-COLUMN-AB"])
def test_gap_candidates_cannot_ship(candidate):
    with pytest.raises(RuleRegistrationError, match="not verified"):
        corpus_rule(candidate)


def test_unknown_candidate_is_rejected():
    with pytest.raises(RuleRegistrationError):
        corpus_rule("NOT-A-RULE")


def test_duplicate_rule_id_is_rejected():
    r = all_rules()[0]
    with pytest.raises(RuleRegistrationError, match="twice"):
        register(r.meta, citations=r.citations)


def test_every_registered_rule_cites_corpus_files(testset_dir):
    import csv

    with (testset_dir.parent / "manifest.csv").open(encoding="utf-8", newline="") as fh:
        files = {r["file"] for r in csv.DictReader(fh)}
    for r in all_rules():
        p = r.meta.provenance
        assert p.source in files and p.page >= 1 and p.effective_from and p.verified_by and p.verified_on, r.meta.id
        assert r.citations and all(c.source in files and c.quote for c in r.citations), r.meta.id


def test_dropped_rules_are_not_registered():
    ids = {r.meta.id for r in all_rules()}
    assert "MM-INCO-001" not in ids
    assert {"CMP-LUT-001", "CMP-CLAIM-001"} <= ids  # restored with GST/Customs documents


def test_engine_version_is_stable():
    assert engine_version() == engine_version()
