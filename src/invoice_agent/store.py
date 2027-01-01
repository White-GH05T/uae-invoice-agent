"""SQLite storage: company data, invoices, what the agent did, and who decided what."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from importlib import resources
from pathlib import Path
from typing import Any

from .checks import Context, match_line
from .models import Invoice, PastInvoice, PurchaseOrder, Vendor

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vendors (id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (number TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history (id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invoices (
  id TEXT PRIMARY KEY, created_at TEXT NOT NULL, filename TEXT NOT NULL, kind TEXT NOT NULL,
  document TEXT NOT NULL, invoice TEXT NOT NULL, checks TEXT NOT NULL, route TEXT NOT NULL,
  report TEXT NOT NULL, run TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'waiting'
);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_id TEXT NOT NULL REFERENCES invoices(id),
  at TEXT NOT NULL, who TEXT NOT NULL, role TEXT NOT NULL, action TEXT NOT NULL, note TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def company_data() -> dict[str, Any]:
    """Your own data from COMPANY_FILE, or the invented company."""
    if own := os.environ.get("COMPANY_FILE"):
        return json.loads(Path(own).read_text("utf-8"))
    return json.loads((resources.files("invoice_agent") / "data" / "company.json").read_text("utf-8"))


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(_SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """One writer at a time, so two people can't approve the same thing at once."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _all(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def close(self) -> None:
        self._db.close()

    # ---------- company data ----------
    def seed(self, data: dict[str, Any] | None = None) -> None:
        """Loads company data if the database is empty."""
        if self._all("SELECT 1 FROM settings LIMIT 1"):
            return
        data = data or company_data()
        with self.transaction() as db:
            db.execute("INSERT INTO settings VALUES ('company', ?)", (json.dumps(data["company"]),))
            if "today" in data:  # invented data stays on its own date, so the samples never grow old
                db.execute("INSERT INTO settings VALUES ('today', ?)", (data["today"],))
            for v in data["vendors"]:
                db.execute("INSERT INTO vendors VALUES (?, ?)", (v["id"], Vendor(**v).model_dump_json()))
            for o in data["orders"]:
                db.execute("INSERT INTO orders VALUES (?, ?)", (o["number"], PurchaseOrder(**o).model_dump_json()))
            for h in data["history"]:
                db.execute("INSERT INTO history VALUES (?, ?)", (h["id"], PastInvoice(**h).model_dump_json()))

    def company(self) -> dict[str, str]:
        return json.loads(self._all("SELECT value FROM settings WHERE key = 'company'")[0]["value"])

    def vendors(self) -> list[Vendor]:
        return [Vendor.model_validate_json(r["body"]) for r in self._all("SELECT body FROM vendors ORDER BY id")]

    def orders(self) -> dict[str, PurchaseOrder]:
        rows = self._all("SELECT body FROM orders ORDER BY number")
        return {o.number: o for o in (PurchaseOrder.model_validate_json(r["body"]) for r in rows)}

    def save_order(self, order: PurchaseOrder) -> None:
        with self._lock:
            self._db.execute("UPDATE orders SET body = ? WHERE number = ?", (order.model_dump_json(), order.number))

    def past(self, except_id: str | None = None) -> list[PastInvoice]:
        found = [PastInvoice.model_validate_json(r["body"]) for r in self._all("SELECT body FROM history ORDER BY id")]
        vendors = self.vendors()
        for row in self._all("SELECT id, invoice, status FROM invoices ORDER BY created_at, id"):
            if row["id"] == except_id:
                continue
            inv = Invoice.model_validate_json(row["invoice"])
            vendor = Context("", vendors, {}).vendor_for(inv)
            found.append(
                PastInvoice(
                    id=row["id"],
                    vendor_trn=vendor.trn if vendor else inv.supplier_trn,
                    invoice_number=inv.invoice_number,
                    invoice_date=inv.invoice_date,
                    total=inv.total,
                    status=row["status"],
                )
            )
        return found

    def context(self, except_id: str | None = None, today: date | None = None) -> Context:
        return Context(
            self.company()["trn"], self.vendors(), self.orders(), self.past(except_id), today or self.today()
        )

    def today(self) -> date:
        fixed = self._all("SELECT value FROM settings WHERE key = 'today'")
        return date.fromisoformat(fixed[0]["value"]) if fixed else date.today()

    # ---------- invoices ----------
    def add_invoice(self, *, filename: str, kind: str, document: str, invoice: Invoice, **parts: str) -> str:
        invoice_id = f"INV-{uuid.uuid4().hex[:8]}"
        with self._lock:
            self._db.execute(
                "INSERT INTO invoices (id, created_at, filename, kind, document, invoice, checks, route, report, run) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    invoice_id, now(), filename, kind, document, invoice.model_dump_json(),
                    parts["checks"], parts["route"], parts["report"], parts["run"],
                ),
            )  # fmt: skip
        return invoice_id

    def update_invoice(self, invoice_id: str, **values: str) -> None:
        allowed = {"checks", "route", "status"}
        if not values or not set(values) <= allowed:
            raise ValueError("unknown column")
        columns = ", ".join(f"{k} = ?" for k in values)
        with self._lock:
            self._db.execute(f"UPDATE invoices SET {columns} WHERE id = ?", (*values.values(), invoice_id))  # noqa: S608

    def invoice(self, invoice_id: str) -> dict[str, Any] | None:
        rows = self._all("SELECT * FROM invoices WHERE id = ?", invoice_id)
        if not rows:
            return None
        row = dict(rows[0])
        for key in ("invoice", "checks", "report", "run"):
            row[key] = json.loads(row[key])
        row["decisions"] = [
            dict(r) for r in self._all("SELECT * FROM decisions WHERE invoice_id = ? ORDER BY id", invoice_id)
        ]
        return row

    def invoices(self) -> list[dict[str, Any]]:
        ids = [r["id"] for r in self._all("SELECT id FROM invoices ORDER BY created_at DESC, rowid DESC")]
        return [found for i in ids if (found := self.invoice(i))]

    def add_decision(self, invoice_id: str, who: str, role: str, action: str, note: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO decisions (invoice_id, at, who, role, action, note) VALUES (?, ?, ?, ?, ?, ?)",
                (invoice_id, now(), who, role, action, note),
            )


def bill_order(order: PurchaseOrder, invoice: Invoice) -> PurchaseOrder:
    """Marks an approved invoice's quantities as billed, so the next invoice can't bill them again."""
    for line in invoice.lines:
        index = match_line(order, line.description)
        if index is not None:
            order.lines[index].invoiced += line.quantity or Decimal(0)
    return order
