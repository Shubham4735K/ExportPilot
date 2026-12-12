"""Rate repository: the only way the engine sees rates, caps and validity windows.

Rules (CLAUDE.md 2, 4, 7): every row carries full provenance; lookups are exact (8-digit HS, exact AIR item);
no row valid on the date means no rate, never a nearby code or an older notification.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal, Protocol

from pydantic import ValidationError

from app.corpus import NotACorpusFile, require_corpus_source
from app.models import Provenance, Scheme

AirTable = Literal["rosctl", "drawback"]


class RateDataError(ValueError):
    """A rate file is malformed or a row lacks provenance. The app must not start with bad rate data."""


@dataclass(frozen=True)
class RateRow:
    row_id: str
    scheme: Scheme
    key: str  # 8-digit HS for RoDTEP; AIR tariff item for RoSCTL / Drawback
    basis: str | None  # "4R" / "4RE" for RoDTEP; "state" / "central" for RoSCTL; None for Drawback
    description: str
    uqc: str | None
    rate_pct: Decimal
    cap_per_unit: Decimal | None
    provenance: Provenance

    def valid_on(self, on: date) -> bool:
        p = self.provenance
        return p.effective_from <= on and (p.effective_to is None or on <= p.effective_to)


@dataclass(frozen=True)
class ValidityWindow:
    window_id: str
    scheme: Scheme
    applies_to: str
    quote: str
    provenance: Provenance

    def contains(self, on: date) -> bool:
        p = self.provenance
        return p.effective_from <= on and (p.effective_to is None or on <= p.effective_to)


@dataclass(frozen=True)
class AirMapping:
    hs_code: str
    table: AirTable
    air_item: str
    condition: str
    hs_code_origin: str
    provenance: Provenance


class RateRepository(Protocol):
    def windows(self, scheme: Scheme) -> list[ValidityWindow]: ...
    def window(self, scheme: Scheme, on: date) -> ValidityWindow | None: ...
    def rodtep(self, hs_code: str, appendix: str, on: date) -> RateRow | None: ...
    def rosctl(self, air_item: str, on: date) -> list[RateRow]: ...
    def drawback(self, air_item: str, on: date) -> RateRow | None: ...
    def air_item(self, hs_code: str, table: AirTable, on: date) -> AirMapping | None: ...
    def all_for_hs(self, hs_code: str, on: date) -> list[RateRow]: ...


def _provenance(row: dict[str, str], name: str, notification_ref: str | None = None) -> Provenance:
    try:
        return Provenance(
            source=row.get("source", ""),
            page=int(row.get("page") or 0),
            effective_from=row.get("effective_from") or None,
            effective_to=row.get("effective_to") or None,
            verified_by=row.get("verified_by", ""),
            verified_on=row.get("verified_on") or None,
            notification_ref=notification_ref,
        )
    except (ValidationError, ValueError) as exc:
        ident = row.get("row_id") or row.get("window_id") or row.get("hs_code")
        raise RateDataError(f"{name} row {ident}: incomplete provenance ({exc})") from exc


def _dec(value: str, name: str, ident: str) -> Decimal | None:
    if value == "":
        return None
    try:
        return Decimal(value)
    except ArithmeticError as exc:
        raise RateDataError(f"{name} row {ident}: {value!r} is not a decimal") from exc


def _read(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise RateDataError(f"missing rate file {path}")
    with path.open(encoding="utf-8", newline="") as fh:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh)]


class CsvRateRepository:
    """Loads data/rates/*.csv once. Used by the app (rates are small) and by tests."""

    def __init__(self, rates_dir: Path, manifest: Path | None = None) -> None:
        self._rows: list[RateRow] = []
        self._windows: list[ValidityWindow] = []
        self._air: list[AirMapping] = []
        self._load(rates_dir)
        self._check_sources(manifest or rates_dir.parent / "manifest.csv")

    def _check_sources(self, manifest: Path) -> None:
        """Every row must cite a corpus file (CLAUDE.md rule 4): no source outside data/manifest.csv."""
        named = [(r.row_id, r.provenance) for r in self._rows]
        named += [(w.window_id, w.provenance) for w in self._windows]
        named += [(f"{m.hs_code}/{m.table}", m.provenance) for m in self._air]
        for ident, prov in named:
            try:
                require_corpus_source(prov.source, manifest, f"rate row {ident}")
            except NotACorpusFile as exc:
                raise RateDataError(str(exc)) from exc

    # -- loading ---------------------------------------------------------------------------------
    def _load(self, d: Path) -> None:
        specs: list[tuple[str, Scheme, str, str | None]] = [
            ("rodtep.csv", "RoDTEP", "hs_code", "appendix"),
            ("rosctl.csv", "RoSCTL", "air_item", "component"),
            ("drawback.csv", "Drawback", "tariff_item", None),
        ]
        seen: set[str] = set()
        for name, scheme, key_col, basis_col in specs:
            for r in _read(d / name):
                rid = r["row_id"]
                if rid in seen:
                    raise RateDataError(f"{name}: duplicate row_id {rid}")
                seen.add(rid)
                rate = _dec(r["rate_pct"], name, rid)
                if rate is None:
                    raise RateDataError(f"{name} row {rid}: rate_pct is required")
                if scheme == "RoDTEP" and not (r[key_col].isdigit() and len(r[key_col]) == 8):
                    raise RateDataError(f"{name} row {rid}: hs_code must be 8 digits")
                self._rows.append(
                    RateRow(
                        row_id=rid,
                        scheme=scheme,
                        key=r[key_col],
                        basis=r[basis_col] if basis_col else None,
                        description=r.get("description", ""),
                        uqc=r.get("uqc") or None,
                        rate_pct=rate,
                        cap_per_unit=_dec(r.get("cap_per_unit", ""), name, rid),
                        provenance=_provenance(r, name, r.get("notification_ref") or None),
                    )
                )
        for r in _read(d / "scheme_validity.csv"):
            self._windows.append(
                ValidityWindow(
                    window_id=r["window_id"],
                    scheme=r["scheme"],  # type: ignore[arg-type]
                    applies_to=r["applies_to"],
                    quote=r["quote"],
                    provenance=_provenance(r, "scheme_validity.csv", r.get("notification_ref") or None),
                )
            )
        for r in _read(d / "hs_air_map.csv"):
            self._air.append(
                AirMapping(
                    hs_code=r["hs_code"],
                    table=r["table"],  # type: ignore[arg-type]
                    air_item=r["air_item"],
                    condition=r["condition"],
                    hs_code_origin=r["hs_code_origin"],
                    provenance=_provenance(r, "hs_air_map.csv"),
                )
            )

    # -- lookups ---------------------------------------------------------------------------------
    def windows(self, scheme: Scheme) -> list[ValidityWindow]:
        return sorted((w for w in self._windows if w.scheme == scheme), key=lambda w: w.provenance.effective_from)

    def window(self, scheme: Scheme, on: date) -> ValidityWindow | None:
        return next((w for w in self.windows(scheme) if w.contains(on)), None)

    def rodtep(self, hs_code: str, appendix: str, on: date) -> RateRow | None:
        return self._one("RoDTEP", hs_code, appendix, on)

    def rosctl(self, air_item: str, on: date) -> list[RateRow]:
        rows = [r for r in self._rows if r.scheme == "RoSCTL" and r.key == air_item and r.valid_on(on)]
        return sorted(rows, key=lambda r: (r.basis != "state", r.row_id))  # state first, then central

    def drawback(self, air_item: str, on: date) -> RateRow | None:
        return self._one("Drawback", air_item, None, on)

    def air_item(self, hs_code: str, table: AirTable, on: date) -> AirMapping | None:
        hits = [
            m
            for m in self._air
            if m.hs_code == hs_code
            and m.table == table
            and m.provenance.effective_from <= on
            and (m.provenance.effective_to is None or on <= m.provenance.effective_to)
        ]
        if len(hits) > 1:
            raise RateDataError(f"hs_air_map.csv: {len(hits)} mappings for {hs_code}/{table} on {on}")
        return hits[0] if hits else None

    def all_for_hs(self, hs_code: str, on: date) -> list[RateRow]:
        out = [r for r in self._rows if r.scheme == "RoDTEP" and r.key == hs_code and r.valid_on(on)]
        for table in ("rosctl", "drawback"):
            m = self.air_item(hs_code, table, on)  # type: ignore[arg-type]
            if m is None:
                continue
            out += (
                self.rosctl(m.air_item, on) if table == "rosctl" else [r for r in [self.drawback(m.air_item, on)] if r]
            )
        return out

    def _one(self, scheme: Scheme, key: str, basis: str | None, on: date) -> RateRow | None:
        hits = [r for r in self._rows if r.scheme == scheme and r.key == key and r.basis == basis and r.valid_on(on)]
        if len(hits) > 1:
            raise RateDataError(f"{scheme}: overlapping rows {[h.row_id for h in hits]} for {key} on {on}")
        return hits[0] if hits else None
