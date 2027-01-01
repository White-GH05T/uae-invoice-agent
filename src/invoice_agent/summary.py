"""What the dashboard shows: the last twelve weeks in numbers."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from importlib import resources
from typing import Any

from .models import Invoice
from .store import Store

WEEKS = 12


@dataclass(frozen=True)
class Row:
    """One checked invoice, as the dashboard sees it."""

    day: date
    supplier: str
    total: Decimal | None  # in dirhams; None when it is missing or in another currency
    route: str
    status: str
    problems: tuple[str, ...] = ()  # the checks that didn't pass
    id: str | None = None

    @property
    def stopped(self) -> bool:
        """A person rejected it, or it says "Don't pay" and nobody has cleared it."""
        return self.status == "rejected" or (self.status == "waiting" and self.route == "blocked")


def rows_from(store: Store) -> list[Row]:
    ctx = store.context()
    found = []
    for row in store.invoices():
        invoice = Invoice.model_validate(row["invoice"])
        vendor = ctx.vendor_for(invoice)
        found.append(
            Row(
                # invented data stays on its own date, so what a visitor adds belongs to that week
                day=min(date.fromisoformat(row["created_at"][:10]), ctx.today),
                supplier=vendor.name if vendor else invoice.supplier_name or "Name not found",
                total=invoice.total if invoice.currency in (None, "AED") else None,
                route=row["route"],
                status=row["status"],
                problems=tuple(c["code"] for c in row["checks"] if c["level"] != "pass"),
                id=row["id"],
            )
        )
    return found


def earlier_rows() -> list[Row]:
    """Invented invoices from the weeks before the demo starts, so its dashboard isn't empty."""
    data = json.loads((resources.files("invoice_agent") / "data" / "earlier.json").read_text("utf-8"))
    return [
        Row(date.fromisoformat(day), supplier, Decimal(total), route, status, tuple(problems))
        for day, supplier, total, route, status, problems in data["invoices"]
    ]


def summarise(rows: Iterable[Row], today: date) -> dict[str, Any]:
    this_week = today - timedelta(days=today.weekday())
    starts = [this_week - timedelta(weeks=n) for n in reversed(range(WEEKS))]
    rows = [r for r in rows if starts[0] <= r.day <= today]

    def amount(some: Iterable[Row]) -> str:
        return str(sum((r.total for r in some if r.total is not None), Decimal(0)))

    weeks = {start: Counter({"blocked": 0, "review": 0, "ready": 0}) for start in starts}
    problems: defaultdict[str, list[Row]] = defaultdict(list)
    suppliers: defaultdict[str, list[Row]] = defaultdict(list)
    for r in rows:
        weeks[r.day - timedelta(days=r.day.weekday())][r.route] += 1
        suppliers[r.supplier].append(r)
        for code in r.problems:
            problems[code].append(r)

    stopped = [r for r in rows if r.stopped]
    by_supplier = [
        {
            "name": name,
            "checked": len(own),
            "with_problems": sum(r.route != "ready" for r in own),
            "stopped": amount(r for r in own if r.stopped),
        }
        for name, own in suppliers.items()
    ]
    return {
        "from": starts[0].isoformat(),
        "to": today.isoformat(),
        "checked": len(rows),
        "passed": sum(r.route == "ready" for r in rows),
        "waiting": sum(r.status == "waiting" for r in rows),
        "stopped": {"count": len(stopped), "amount": amount(stopped)},
        "weeks": [{"start": start.isoformat(), **counts} for start, counts in weeks.items()],
        "problems": sorted(
            ({"code": code, "count": len(own), "amount": amount(own)} for code, own in problems.items()),
            key=lambda p: (-p["count"], p["code"]),
        ),
        "suppliers": sorted(by_supplier, key=lambda s: (-Decimal(s["stopped"]), s["name"])),
        "largest": [
            {
                "id": r.id,
                "day": r.day.isoformat(),
                "supplier": r.supplier,
                "total": str(r.total),
                "problems": r.problems,
            }
            for r in sorted((r for r in stopped if r.total is not None), key=lambda r: -r.total)[:5]
        ],
    }
