"""Rule registry. A rule cannot be registered without complete provenance that points at a corpus file
(CLAUDE.md rule 4): the source of the rule and of every citation must be listed in data/manifest.csv.

Two kinds of rule:
- finding rules: Shipment -> list[ValidationFinding] (mismatch, compliance), run by the engine in order;
- decision rules: metadata only (eligibility, amount); the eligibility module applies them and cites them.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from app.config import get_settings
from app.corpus import NotACorpusFile, require_corpus_source
from app.models import Citation, Provenance, Rule, Shipment, ValidationFinding

FindingFn = Callable[[Shipment], list[ValidationFinding]]


class RuleRegistrationError(ValueError):
    pass


@dataclass(frozen=True)
class RegisteredRule:
    meta: Rule
    citations: tuple[Citation, ...]
    fn: FindingFn | None = None


_REGISTRY: dict[str, RegisteredRule] = {}


def register(meta: Rule, citations: tuple[Citation, ...] = (), fn: FindingFn | None = None) -> RegisteredRule:
    if meta.id in _REGISTRY:
        raise RuleRegistrationError(f"rule {meta.id} registered twice")
    p = meta.provenance
    if not (p.source and p.page and p.effective_from and p.verified_by and p.verified_on):
        raise RuleRegistrationError(f"rule {meta.id}: incomplete provenance")
    if not citations:
        raise RuleRegistrationError(f"rule {meta.id}: every rule must cite the corpus")
    manifest = get_settings().data_dir / "manifest.csv"
    try:
        require_corpus_source(p.source, manifest, f"rule {meta.id}")
        for c in citations:
            require_corpus_source(c.source, manifest, f"rule {meta.id} citation")
    except NotACorpusFile as exc:
        raise RuleRegistrationError(str(exc)) from exc
    reg = RegisteredRule(meta=meta, citations=citations, fn=fn)
    _REGISTRY[meta.id] = reg
    return reg


def finding_rule(
    rule_id: str, area: str, severity: str, title: str, cites: list[str], version: str = "1"
) -> Callable[[FindingFn], FindingFn]:
    """Decorator for mismatch/compliance rules. `cites`: verified candidate ids in rules_candidates.json;
    provenance comes from the first, citations from all."""
    if not cites:
        raise RuleRegistrationError(f"rule {rule_id}: cites is empty")
    prov, citations = _combined(cites)

    def wrap(fn: FindingFn) -> FindingFn:
        meta = Rule(id=rule_id, area=area, severity=severity, title=title, cites=list(cites), provenance=prov,
                    version=version)  # fmt: skip
        register(meta, citations=citations, fn=fn)
        return fn

    return wrap


def get(rule_id: str) -> RegisteredRule:
    return _REGISTRY[rule_id]


def finding_rules() -> list[RegisteredRule]:
    return [r for r in _REGISTRY.values() if r.fn is not None]


def all_rules() -> list[RegisteredRule]:
    return list(_REGISTRY.values())


def engine_version() -> str:
    payload = json.dumps(sorted((r.meta.id, r.meta.version) for r in _REGISTRY.values()))
    return "engine-" + hashlib.sha256(payload.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------------------------
# Provenance helpers
# ---------------------------------------------------------------------------------------------
@lru_cache
def _candidates() -> dict[str, dict]:
    data = json.loads(get_settings().rules_file.read_text(encoding="utf-8"))
    return {r["id"]: r for r in data["rules"]}


def corpus_rule(candidate_id: str) -> tuple[Provenance, tuple[Citation, ...]]:
    """Provenance and citations of a verified rule in data/rules/rules_candidates.json."""
    c = _candidates().get(candidate_id)
    if c is None:
        raise RuleRegistrationError(f"{candidate_id} not in rules_candidates.json")
    if not (c.get("verified_by") and c.get("verified_on") and c.get("sources")):
        raise RuleRegistrationError(f"{candidate_id} is not verified against the page image; it cannot ship")
    first = c["sources"][0]
    prov = Provenance(
        source=first["source"],
        page=first["page"],
        effective_from=c["effective_from"],
        effective_to=c["effective_to"],
        verified_by=c["verified_by"],
        verified_on=c["verified_on"],
    )
    cites = tuple(
        Citation(key=candidate_id, source=s["source"], page=s["page"], quote=s["quote"]) for s in c["sources"]
    )
    return prov, cites


def decision_rule(rule_id: str, area: str, title: str, candidate_id: str, version: str = "1") -> RegisteredRule:
    prov, cites = corpus_rule(candidate_id)
    meta = Rule(id=rule_id, area=area, severity="info", title=title, cites=[candidate_id], provenance=prov,
                version=version)  # fmt: skip
    return register(meta, citations=cites)


def _combined(candidate_ids: list[str]) -> tuple[Provenance, tuple[Citation, ...]]:
    prov, cites = corpus_rule(candidate_ids[0])
    for cid in candidate_ids[1:]:
        cites += corpus_rule(cid)[1]
    return prov, cites
