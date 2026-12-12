"""A rule without full provenance, or an unverified corpus rule, must not register (CLAUDE.md rule 4)."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.models import Provenance, Rule
from app.rules import engine  # noqa: F401  (registers the catalogue)
from app.rules.registry import (
    RuleRegistrationError,
    all_rules,
    corpus_rule,
    engine_version,
    project_provenance,
    register,
)


def test_provenance_requires_all_six_fields():
    with pytest.raises(ValidationError):
        Provenance(source="x.pdf", page=1, effective_from=date(2024, 1, 1), effective_to=None, verified_by="")
    with pytest.raises(ValidationError):
        Provenance(source="", page=1, effective_from=date(2024, 1, 1), effective_to=None, verified_by="a",
                   verified_on=date(2026, 1, 1))  # fmt: skip


def test_rule_without_provenance_is_rejected():
    with pytest.raises(ValidationError):
        Rule(id="X-1", area="mismatch", severity="blocker", title="t", version="1")  # type: ignore[call-arg]


def test_unverified_corpus_rule_cannot_ship():
    with pytest.raises(RuleRegistrationError, match="not verified"):
        corpus_rule("CMP-CLAIM")  # a 'gap' entry in rules_candidates.json


def test_unknown_corpus_rule_is_rejected():
    with pytest.raises(RuleRegistrationError):
        corpus_rule("NOT-A-RULE")


def test_eligibility_rule_must_cite_corpus():
    meta = Rule(id="EL-TEST", area="eligibility", severity="info", title="t", version="1",
                provenance=project_provenance("test"))  # fmt: skip
    with pytest.raises(RuleRegistrationError, match="cite"):
        register(meta)


def test_duplicate_rule_id_is_rejected():
    existing = all_rules()[0].meta
    with pytest.raises(RuleRegistrationError, match="twice"):
        register(existing)


def test_every_registered_rule_has_full_provenance():
    for r in all_rules():
        p = r.meta.provenance
        assert p.source and p.page >= 1 and p.effective_from and p.verified_by and p.verified_on
        if r.meta.area in ("eligibility", "amount"):
            assert r.citations, r.meta.id


def test_engine_version_is_stable():
    assert engine_version() == engine_version()
