"""Data access for purchase orders. The only module that queries purchase_orders,
purchase_order_versions, purchase_order_documents, purchase_order_assignments and po_flag_resolutions."""
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import (
    PoFlagResolution, PurchaseOrder, PurchaseOrderAssignment, PurchaseOrderDocument, PurchaseOrderVersion,
)


class PurchaseOrderRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, po_id: int) -> PurchaseOrder | None:
        return self.db.get(PurchaseOrder, po_id)

    def all(self) -> list[PurchaseOrder]:
        return list(self.db.scalars(select(PurchaseOrder).order_by(PurchaseOrder.party_id, func.lower(PurchaseOrder.number))))

    def find(self, party_id: int, number: str) -> PurchaseOrder | None:
        """Case-insensitive, within the bill-to party."""
        return self.db.scalar(select(PurchaseOrder).where(PurchaseOrder.party_id == party_id,
                                                          func.lower(PurchaseOrder.number) == number.lower()))

    def versions(self, po_ids: list[int]) -> dict[int, list[PurchaseOrderVersion]]:
        """{PO id: its versions, oldest first}."""
        out: dict[int, list[PurchaseOrderVersion]] = {i: [] for i in po_ids}
        if po_ids:
            for v in self.db.scalars(select(PurchaseOrderVersion).where(PurchaseOrderVersion.purchase_order_id.in_(po_ids))
                                     .order_by(PurchaseOrderVersion.version)):
                out[v.purchase_order_id].append(v)
        return out

    def assignment_ids(self, po_ids: list[int]) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {i: [] for i in po_ids}
        if po_ids:
            for link in self.db.scalars(select(PurchaseOrderAssignment)
                                        .where(PurchaseOrderAssignment.purchase_order_id.in_(po_ids))
                                        .order_by(PurchaseOrderAssignment.assignment_id)):
                out[link.purchase_order_id].append(link.assignment_id)
        return out

    def pos_of_assignments(self, assignment_ids: list[int]) -> dict[int, list[int]]:
        """{assignment id: the POs that cover it}."""
        out: dict[int, list[int]] = {i: [] for i in assignment_ids}
        if assignment_ids:
            for link in self.db.scalars(select(PurchaseOrderAssignment)
                                        .where(PurchaseOrderAssignment.assignment_id.in_(assignment_ids))):
                out[link.assignment_id].append(link.purchase_order_id)
        return out

    def documents(self, po_id: int) -> list[PurchaseOrderDocument]:
        return list(self.db.scalars(select(PurchaseOrderDocument).where(PurchaseOrderDocument.purchase_order_id == po_id)
                                    .order_by(PurchaseOrderDocument.version)))

    def resolutions(self, po_ids: list[int]) -> dict[int, list[PoFlagResolution]]:
        out: dict[int, list[PoFlagResolution]] = {i: [] for i in po_ids}
        if po_ids:
            for r in self.db.scalars(select(PoFlagResolution).where(PoFlagResolution.purchase_order_id.in_(po_ids))
                                     .order_by(PoFlagResolution.id)):
                out[r.purchase_order_id].append(r)
        return out

    def stage(self, row: object) -> None:
        """Adds a row without committing (the caller commits it with its audit entry)."""
        self.db.add(row)
        self.db.flush()

    def replace_assignments(self, po_id: int, assignment_ids: list[int]) -> None:
        """Stages the new set in place of the old; the caller commits."""
        self.db.execute(delete(PurchaseOrderAssignment).where(PurchaseOrderAssignment.purchase_order_id == po_id))
        self.db.add_all([PurchaseOrderAssignment(purchase_order_id=po_id, assignment_id=a) for a in assignment_ids])
        self.db.flush()
