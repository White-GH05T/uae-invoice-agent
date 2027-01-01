"""Measures the system on labelled invoices and questions. Run it with `invoice-agent eval`."""

from __future__ import annotations

import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from .agent import process
from .chat import MIN_SIMILARITY
from .llm import Model, make_model
from .models import ExtractedInvoice, normalize
from .policy import default_search
from .store import Store

FOLDER = Path("evals")
# The limits CI enforces. Letting a bad invoice through is the one mistake that is never acceptable.
GATES = {"let_through": 0, "route_accuracy_readable": 0.99, "search_top3": 0.85}
FIELDS = ("supplier_trn", "buyer_trn", "invoice_number", "invoice_date", "po_number", "currency", "subtotal",
          "vat_total", "total", "iban")  # fmt: skip


def score_invoices(model: Model, cases: list[dict[str, Any]]) -> dict[str, Any]:
    store = Store()
    store.seed()  # every case starts from the same records, and nothing is saved between them
    rows = []
    for n, case in enumerate(cases, 1):
        result = process(store, model, "case.txt", case["document"].encode())
        truth = normalize(ExtractedInvoice.model_validate(case["truth"]))
        got = {c.code for c in result.checks if c.level != "pass"}
        want = set(case["problems"])
        rows.append(
            {
                "id": case["id"],
                "layout": case["layout"],
                "expected": case["route"],
                "got": result.route.value,
                "missed": sorted(want - got),
                "extra": sorted(got - want),
                "wrong_fields": [f for f in FIELDS if getattr(result.invoice, f) != getattr(truth, f)],
                "fallback": "ai_unavailable" in got,
                "ms": result.run["ms"],
                "cost_usd": result.run["cost_usd"],
            }
        )
        if model.name != "offline":
            print(f"\r{n}/{len(cases)}", end="", flush=True)
    return {"rows": rows, "all": summary(rows), "by_layout": {k: summary(v) for k, v in _group(rows).items()}}


def _group(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[row["layout"]].append(row)
    return groups


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    bad = [r for r in rows if r["expected"] != "ready"]
    good = [r for r in rows if r["expected"] == "ready"]
    costs = [Decimal(r["cost_usd"]) for r in rows if r["cost_usd"] is not None]
    times = sorted(r["ms"] for r in rows)
    return {
        "invoices": len(rows),
        "let_through": sum(r["got"] == "ready" for r in bad),
        "bad_invoices": len(bad),
        "held_for_nothing": sum(r["got"] != "ready" for r in good),
        "good_invoices": len(good),
        "route_accuracy": _share(r["got"] == r["expected"] for r in rows),
        "exact_problems": _share(not r["missed"] and not r["extra"] for r in rows),
        "field_accuracy": 1 - sum(len(r["wrong_fields"]) for r in rows) / max(1, len(rows) * len(FIELDS)),
        "fallbacks": sum(r["fallback"] for r in rows),
        "median_ms": median(times) if times else 0,
        "p95_ms": times[int(0.95 * (len(times) - 1))] if times else 0,
        "cost_per_invoice_usd": str(round(sum(costs) / len(costs), 5)) if len(costs) == len(rows) and rows else None,
    }


def _share(values: Any) -> float:
    found = list(values)
    return round(sum(found) / len(found), 4) if found else 0.0


def score_search(questions: list[dict[str, Any]], split: str = "test") -> dict[str, Any]:
    chosen = [q for q in questions if q["set"] == split]
    covered = [q for q in chosen if q["section"]]
    outside = [q for q in chosen if not q["section"]]
    search = default_search()
    out: dict[str, Any] = {"questions": len(covered), "outside": len(outside)}
    for method in ("words", "trigrams", "combined"):
        ranks = [[h.section.id for h in search.search(q["q"], method=method)] for q in covered]
        pairs = list(zip(ranks, covered, strict=True))
        out[method] = {
            "top1": _share(r[:1] == [q["section"]] for r, q in pairs),
            "top3": _share(q["section"] in r for r, q in pairs),
        }

    def refuses(question: str) -> bool:
        return not any(h.similarity >= MIN_SIMILARITY for h in search.search(question))

    out["refused_outside"] = _share(refuses(q["q"]) for q in outside)
    out["refused_covered"] = _share(refuses(q["q"]) for q in covered)
    return out


def report(model: str, invoices: dict[str, Any], search: dict[str, Any]) -> str:
    def percent(x: float) -> str:
        return f"{x * 100:.1f}%"

    lines = [
        f"Model: {model}",
        "",
        "| Layout | Invoices | Bad ones let through | Good ones held | Right route | Exact problems | Fields right |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, s in [*invoices["by_layout"].items(), ("**All**", invoices["all"])]:
        lines.append(
            f"| {name} | {s['invoices']} | {s['let_through']} of {s['bad_invoices']} | "
            f"{s['held_for_nothing']} of {s['good_invoices']} | {percent(s['route_accuracy'])} | "
            f"{percent(s['exact_problems'])} | {percent(s['field_accuracy'])} |"
        )
    total = invoices["all"]
    cost = total["cost_per_invoice_usd"]
    lines += [
        "",
        f"Time per invoice: {total['median_ms']} ms (median), {total['p95_ms']} ms (95th percentile). "
        f"AI cost per invoice: {'unknown' if cost is None else '$' + cost}. AI fallbacks: {total['fallbacks']}.",
        "",
        "| Policy search | First result right | In the top 3 |",
        "| --- | --- | --- |",
    ]
    for method in ("words", "trigrams", "combined"):
        lines.append(f"| {method} | {percent(search[method]['top1'])} | {percent(search[method]['top3'])} |")
    lines += [
        "",
        f"Questions the policy doesn't cover, correctly refused: {percent(search['refused_outside'])} of "
        f"{search['outside']}. Covered questions refused by mistake: {percent(search['refused_covered'])} of "
        f"{search['questions']}.",
    ]
    return "\n".join(lines)


def run(model_name: str | None, limit: int | None, save: Path | None, gate: bool) -> int:
    model = make_model(model_name)
    text = (FOLDER / "invoices.jsonl").read_text("utf-8")
    cases = [json.loads(line) for line in text.splitlines()][:limit]
    questions = json.loads((FOLDER / "questions.json").read_text("utf-8"))["questions"]
    invoices, search = score_invoices(model, cases), score_search(questions)
    print("\n" + report(model.name, invoices, search))
    for row in invoices["rows"]:
        if row["got"] != row["expected"] and row["layout"] != "letter":
            print(f"\nWrong: {row}")
    if save:
        save.parent.mkdir(parents=True, exist_ok=True)
        save.write_text(json.dumps({"model": model.name, "invoices": invoices, "search": search}, indent=1) + "\n")
    if not gate:
        return 0
    # The offline reader can't read free text, so it is judged on the layouts it can read.
    readable = [r for r in invoices["rows"] if r["layout"] != "letter" or model.name != "offline"]
    failures = [
        name
        for name, bad in (
            ("a bad invoice was let through", invoices["all"]["let_through"] > GATES["let_through"]),
            ("too many wrong routes", summary(readable)["route_accuracy"] < GATES["route_accuracy_readable"]),
            ("policy search got worse", search["combined"]["top3"] < GATES["search_top3"]),
        )
        if bad
    ]
    print("\nGate failed: " + ", ".join(failures) if failures else "\nGate passed.")
    return 1 if failures else 0
