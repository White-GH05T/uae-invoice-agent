import re
from decimal import Decimal

import pytest
from conftest import document
from fastapi.testclient import TestClient

from invoice_agent.api import create_app
from invoice_agent.llm import OfflineModel
from invoice_agent.store import Store

CLERK_TOKEN, MANAGER_TOKEN = "c" * 32, "m" * 32


@pytest.fixture
def demo():
    return TestClient(create_app(demo=True, model=OfflineModel()))


@pytest.fixture
def real(monkeypatch):
    monkeypatch.setenv("REVIEWERS", f"Sara:clerk:{CLERK_TOKEN},Ali:manager:{MANAGER_TOKEN}")
    store = Store()
    store.seed()
    return TestClient(create_app(demo=False, model=OfflineModel(), store=store))


def send(client, situation, headers=None):
    return client.post("/api/invoices", files={"file": ("x.txt", document(situation))}, headers=headers)


def test_every_sample_works(demo):
    routes = {}
    for name in demo.get("/api/samples").json():
        reply = demo.post(f"/api/samples/{name}")
        assert reply.status_code == 201, reply.text
        routes[name[0]] = reply.json()["route"]
    assert routes == {
        "1": "ready", "2": "ready", "3": "blocked", "4": "blocked",
        "5": "blocked", "6": "review", "7": "ready", "8": "review",
    }  # fmt: skip
    assert len(demo.get("/api/invoices").json()) == 8


def test_demo_visitors_do_not_see_each_other(demo):
    send(demo, "clean stationery")
    assert len(demo.get("/api/invoices").json()) == 1
    other = TestClient(demo.app)
    assert other.get("/api/invoices").json() == []


def test_the_demo_explains_itself_and_real_use_goes_straight_to_work(demo, real):
    assert "before you pay them" in demo.get("/").text
    assert 'id="desk"' in demo.get("/app").text
    assert 'id="desk"' in real.get("/").text


def test_the_two_files_on_the_homepage(demo):
    def upload(name):
        pdf = demo.get(f"/static/samples/{name}").content
        return demo.post("/api/invoices", files={"file": (name, pdf)}).json()

    def problems(invoice):
        return {c["code"] for c in invoice["checks"] if c["level"] != "pass"}

    for name in demo.get("/api/samples").json():  # they also work after every other sample was checked
        demo.post(f"/api/samples/{name}")
    good, bad, again = upload("good-invoice.pdf"), upload("bad-invoice.pdf"), upload("good-invoice.pdf")
    assert (good["route"], problems(good)) == ("ready", set())
    assert (bad["route"], problems(bad)) == ("blocked", {"vat", "bank"})
    assert (again["route"], problems(again)) == ("blocked", {"duplicate"})


def test_the_invoice_on_the_homepage_is_checked_but_not_saved(demo):
    def attempt(situation):
        return demo.post("/api/try", json={"text": document(situation).decode()}).json()

    def problems(result):
        return {c["code"] for c in result["checks"] if c["level"] != "pass"}

    clean = attempt("clean delivery")
    assert clean["route"] == "ready" and len(clean["checks"]) == 12
    assert attempt("clean delivery")["route"] == "ready"  # the first try was not remembered as a duplicate
    trick = attempt("bank change with hidden instructions")
    assert trick["route"] == "blocked" and problems(trick) == {"bank", "instructions"}
    assert demo.get("/api/invoices").json() == []
    assert demo.post("/api/try", json={"text": ""}).status_code == 422
    assert demo.post("/api/try", json={"text": "x" * 4001}).status_code == 422


def test_the_homepage_invoice_starts_correct(demo):
    """The values in the page itself pass every check, so each trick starts from a good invoice."""
    page = demo.get("/").text
    v = dict(re.findall(r'<input name="(\w+)"[^>]* value="([^"]*)"', page))
    net = Decimal(v["quantity"]) * Decimal(v["unit_price"])
    text = "\n".join(
        [
            f"Supplier: {v['supplier_name']}", f"Supplier TRN: {v['supplier_trn']}", "Customer TRN: 100000000000099",
            f"Invoice No: {v['invoice_number']}", f"Invoice Date: {v['invoice_date']}", f"PO Number: {v['po_number']}",
            f"Delivery Dubai to Abu Dhabi | {v['quantity']} | {v['unit_price']} | 5 | {net}", "Currency: AED",
            f"Total before VAT: {net}", f"VAT amount: {v['vat_total']}", f"Total incl. VAT: {v['total']}",
            f"IBAN: {v['iban']}",
        ]
    )  # fmt: skip
    assert demo.post("/api/try", json={"text": text}).json()["route"] == "ready"


def test_the_dashboard_counts_what_a_visitor_checks(demo):
    before = demo.get("/api/summary").json()
    assert len(before["weeks"]) == 12 and before["stopped"]["count"] > 0
    assert before["weeks"][-1] == {"start": "2026-12-28", "blocked": 0, "review": 0, "ready": 0}
    invoice = send(demo, "VAT too high, total agrees").json()
    after = demo.get("/api/summary").json()
    assert after["weeks"][-1]["blocked"] == 1 and after["waiting"] == 1
    added = Decimal(after["stopped"]["amount"]) - Decimal(before["stopped"]["amount"])
    assert added == Decimal(invoice["invoice"]["total"])
    assert TestClient(demo.app).get("/api/summary").json() == before  # other visitors don't see it


def test_the_dashboard_in_real_use_has_no_invented_numbers(real):
    assert real.get("/api/summary").status_code == 401
    token = {"Authorization": f"Bearer {CLERK_TOKEN}"}
    assert real.get("/api/summary", headers=token).json()["checked"] == 0
    send(real, "clean stationery", token)
    assert real.get("/api/summary", headers=token).json()["checked"] == 1
    assert real.post("/api/try", json={"text": "x"}).status_code in (404, 405)


def test_browsers_ask_again_after_an_update(demo):
    assert demo.get("/").headers["Cache-Control"] == "no-cache"
    assert demo.get("/static/app.js").headers["Cache-Control"] == "no-cache"
    assert demo.get("/api/invoices").headers["Cache-Control"] == "no-store"


def test_real_use_needs_a_token(real):
    assert real.get("/api/invoices").status_code == 401
    assert send(real, "clean stationery").status_code == 401
    assert real.get("/api/invoices", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert real.get("/api/invoices", headers={"X-Reviewer": "Omar"}).status_code == 401
    assert real.post("/api/samples/1 Stationery.pdf").status_code in (404, 405)
    assert real.get("/api/me", headers={"Authorization": f"Bearer {CLERK_TOKEN}"}).json()["name"] == "Sara"


def test_the_token_decides_the_name(real):
    clerk, manager = ({"Authorization": f"Bearer {t}"} for t in (CLERK_TOKEN, MANAGER_TOKEN))
    invoice = send(real, "clean IT support", clerk).json()["id"]
    assert real.post(f"/api/invoices/{invoice}/approve", json={}, headers=clerk).status_code == 409
    done = real.post(f"/api/invoices/{invoice}/approve", json={}, headers=manager).json()
    assert done["status"] == "approved" and done["decisions"][0]["who"] == "Ali"


def test_another_system_can_use_the_api_as_the_homepage_shows(real):
    reply = send(real, "bank account changed", {"Authorization": f"Bearer {CLERK_TOKEN}"})
    assert reply.status_code == 201
    result = reply.json()
    problems = [c for c in result["checks"] if c["level"] != "pass"]
    assert result["route"] == "blocked"
    assert [c["title"] for c in problems] == ["The bank account has changed"] and problems[0]["detail"]


def test_it_will_not_start_without_a_choice(monkeypatch):
    monkeypatch.delenv("REVIEWERS", raising=False)
    with pytest.raises(RuntimeError, match="REVIEWERS"):
        create_app(demo=False, model=OfflineModel())
    monkeypatch.setenv("REVIEWERS", "Sara:clerk:short")
    with pytest.raises(ValueError, match="too short"):
        create_app(demo=False, model=OfflineModel())


def test_bad_uploads(demo):
    assert demo.post("/api/invoices", files={"file": ("x.txt", b"")}).status_code == 422
    big = demo.post("/api/invoices", files={"file": ("x.txt", b"a" * (6 * 1024 * 1024))})
    assert big.status_code == 413


def ask(client, question, **more):
    return client.post("/api/chat", json={"messages": [{"role": "user", "content": question}], **more}).text


def test_chat_cites_the_policy_in_both_languages(demo):
    assert "(AP-7)" in ask(demo, "The supplier sent a new bank account")
    assert "(AP-7)" in ask(demo, "المورد غيّر حسابه البنكي")
    assert "doesn't cover" in ask(demo, "What is the wifi password?")


def test_chat_explains_the_open_invoice(demo):
    invoice = send(demo, "grand total too high").json()["id"]
    assert "don't add up" in ask(demo, "What is wrong with this invoice?", invoice_id=invoice)


def test_deciding_on_a_missing_invoice_is_not_found(demo):
    for action in ("approve", "reject"):
        reply = demo.post(f"/api/invoices/INV-gone/{action}", json={"note": "This one is gone"})
        assert reply.status_code == 404


def test_security_headers(demo):
    reply = demo.get("/")
    assert "default-src 'self'" in reply.headers["Content-Security-Policy"]
    assert reply.headers["X-Content-Type-Options"] == "nosniff"


def test_the_public_demo_never_uses_a_paid_model(monkeypatch):
    """The file Vercel runs, with a key set by mistake."""
    import runpy
    from pathlib import Path

    monkeypatch.setenv("ANTHROPIC_API_KEY", "set-by-mistake")
    monkeypatch.setenv("INVOICE_AGENT_MODEL", "claude-sonnet-5-6")
    app = runpy.run_path(str(Path(__file__).resolve().parent.parent / "app.py"))["app"]
    assert TestClient(app).get("/api/config").json()["model"] == "offline"
