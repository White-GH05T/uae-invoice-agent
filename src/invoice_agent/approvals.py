"""Who may approve what. People decide here; the AI has no way to call this."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal

from .checks import route_for, run_checks
from .models import Invoice, Level
from .store import Store, bill_order

CLERK_LIMIT = Decimal(10_000)
MANAGER_LIMIT = Decimal(50_000)
NEVER_OVERRIDE = {"duplicate", "maths", "trn"}


class NotAllowed(Exception):
    """The message is shown to the person who tried."""


@dataclass(frozen=True)
class Reviewer:
    name: str
    role: str  # clerk or manager


def approve(store: Store, invoice_id: str, who: Reviewer, note: str = "") -> str:
    """Records an approval and returns the new status: approved, or waiting for a second manager."""
    note = note.strip()
    with store.transaction():
        row = store.invoice(invoice_id)
        if not row:
            raise NotAllowed("This invoice doesn't exist.")
        if row["status"] != "waiting":
            raise NotAllowed(f"This invoice is already {row['status']}.")

        # The world may have changed since the invoice arrived, so check again before money can move.
        invoice = Invoice.model_validate(row["invoice"])
        checks = run_checks(invoice, store.context(except_id=invoice_id), row["document"], row["kind"])
        failed = [c for c in checks if c.level != Level.PASS]
        blocked = [c for c in checks if c.level == Level.BLOCK]

        for c in blocked:
            if c.code in NEVER_OVERRIDE:
                raise NotAllowed(f"{c.title}. Reject it and ask the supplier for a corrected invoice.")
        if blocked and who.role != "manager":
            raise NotAllowed(f"{blocked[0].title}. Only a manager can clear this.")
        if failed and len(note) < 10:
            raise NotAllowed("Write a note that explains how each problem was resolved.")
        if invoice.total is None:
            raise NotAllowed("The total is missing, so this invoice can't be approved.")

        previous = {d["who"] for d in row["decisions"] if d["action"] == "approve"}
        if who.name in previous:
            raise NotAllowed("You already approved this. A different manager must approve it too.")
        # A foreign amount can't be compared with limits in dirhams, so it needs the highest level.
        large = invoice.total > MANAGER_LIMIT or invoice.currency != "AED"
        if who.role != "manager" and (large or invoice.total > CLERK_LIMIT):
            raise NotAllowed("This amount needs a manager.")

        store.add_decision(invoice_id, who.name, who.role, "approve", note)
        status = "waiting" if large and not previous else "approved"
        store.update_invoice(
            invoice_id,
            status=status,
            route=route_for(checks).value,
            checks=json.dumps([c.model_dump(mode="json") for c in checks]),
        )
        if status == "approved" and invoice.po_number and (order := store.orders().get(invoice.po_number)):
            store.save_order(bill_order(order, invoice))
        return status


def reject(store: Store, invoice_id: str, who: Reviewer, note: str) -> str:
    if len(note.strip()) < 10:
        raise NotAllowed("Write a note that says why it is rejected.")
    with store.transaction():
        row = store.invoice(invoice_id)
        if not row:
            raise NotAllowed("This invoice doesn't exist.")
        if row["status"] != "waiting":
            raise NotAllowed(f"This invoice is already {row['status']}.")
        store.add_decision(invoice_id, who.name, who.role, "reject", note.strip())
        store.update_invoice(invoice_id, status="rejected")
    return "rejected"
