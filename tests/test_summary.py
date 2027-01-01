from datetime import date
from decimal import Decimal

from invoice_agent.summary import Row, earlier_rows, summarise

TODAY = date(2026, 12, 30)  # a Wednesday


def row(day="2026-12-29", total="100.00", route="ready", status="waiting", problems=(), supplier="A"):
    return Row(date.fromisoformat(day), supplier, total and Decimal(total), route, status, problems)


def test_what_counts_as_stopped():
    rows = [
        row(route="blocked", problems=("vat",)),  # nobody has cleared it
        row(route="blocked", status="rejected", problems=("vat", "bank")),
        row(route="review", status="rejected", problems=("dates",)),
        row(route="blocked", status="approved", problems=("bank",)),  # a manager cleared it
        row(route="review", problems=("dates",)),
        row(status="approved"),
    ]
    found = summarise(rows, TODAY)
    assert found["stopped"] == {"count": 3, "amount": "300.00"}
    assert (found["checked"], found["passed"], found["waiting"]) == (6, 1, 2)
    assert [(p["code"], p["count"]) for p in found["problems"]] == [("bank", 2), ("dates", 2), ("vat", 2)]


def test_only_the_last_twelve_weeks():
    rows = [row("2026-10-12"), row("2026-10-11"), row("2026-12-28"), row("2027-01-05")]
    found = summarise(rows, TODAY)
    assert found["checked"] == 2 and found["from"] == "2026-10-12"
    assert [w["ready"] for w in found["weeks"]] == [1, *[0] * 10, 1]


def test_an_unknown_total_is_counted_without_an_amount():
    found = summarise([row(total=None, route="blocked", problems=("maths",))], TODAY)
    assert found["stopped"] == {"count": 1, "amount": "0"} and found["largest"] == []


def test_no_invoices_yet():
    found = summarise([], TODAY)
    assert found["checked"] == 0 and found["problems"] == found["suppliers"] == [] and len(found["weeks"]) == 12


def test_the_invented_weeks_fit_the_dashboard():
    rows = earlier_rows()
    found = summarise(rows, date(2026, 12, 28))
    assert found["checked"] == len(rows)
    assert found["weeks"][-1]["ready"] == 0  # this week belongs to the visitor
    assert all(bool(r.problems) == (r.route != "ready") for r in rows)
