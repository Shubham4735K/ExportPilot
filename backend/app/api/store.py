"""In-memory store for the single-workspace demo (SPEC §1). Swap for a Postgres repository behind the same methods."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock

from app.models import Document, EvaluationResult, Shipment


@dataclass
class ShipmentRecord:
    shipment: Shipment
    updated_at: datetime
    evaluation: EvaluationResult | None = None
    documents: dict[str, Document] = field(default_factory=dict)
    audit: list[dict] = field(default_factory=list)  # {inputs_hash, engine_version, evaluated_at, totals}


class Store:
    def __init__(self) -> None:
        self._lock = Lock()
        self._shipments: dict[str, ShipmentRecord] = {}
        self._documents: dict[str, str] = {}  # document id -> shipment id

    def put(self, s: Shipment) -> ShipmentRecord:
        with self._lock:
            rec = self._shipments.get(s.id)
            if rec is None:
                rec = ShipmentRecord(shipment=s, updated_at=datetime.now(UTC))
                self._shipments[s.id] = rec
            else:
                rec.shipment, rec.updated_at, rec.evaluation = s, datetime.now(UTC), None
            return rec

    def get(self, shipment_id: str) -> ShipmentRecord | None:
        return self._shipments.get(shipment_id)

    def all(self) -> list[ShipmentRecord]:
        return sorted(self._shipments.values(), key=lambda r: r.updated_at, reverse=True)

    def save_evaluation(self, shipment_id: str, result: EvaluationResult) -> None:
        with self._lock:
            rec = self._shipments[shipment_id]
            rec.evaluation = result
            rec.audit.append({"inputs_hash": result.inputs_hash, "engine_version": result.engine_version,
                              "evaluated_at": result.evaluated_at.isoformat(), "total": str(result.totals.total)})  # fmt: skip

    def add_document(self, doc: Document) -> None:
        with self._lock:
            self._shipments[doc.shipment_id].documents[doc.id] = doc
            self._documents[doc.id] = doc.shipment_id

    def document(self, doc_id: str) -> Document | None:
        sid = self._documents.get(doc_id)
        return None if sid is None else self._shipments[sid].documents.get(doc_id)

    def clear(self) -> None:
        with self._lock:
            self._shipments.clear()
            self._documents.clear()
