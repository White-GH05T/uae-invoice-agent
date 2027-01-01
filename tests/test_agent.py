import json
from types import SimpleNamespace

import pytest
from conftest import CASES, ScriptedModel, block, document

from invoice_agent.agent import process
from invoice_agent.llm import ClaudeModel, ModelError, OfflineModel
from invoice_agent.models import ExtractedInvoice
from invoice_agent.readers import UnreadableDocument


def finish(recommendation="ready", **more):
    return ("finish", {"recommendation": recommendation, "summary": "All good.", **more})


@pytest.mark.parametrize("case", [c for c in CASES.values() if c["route"] != "ready"], ids=lambda c: c["id"])
def test_a_cheating_model_can_never_release_a_bad_invoice(store, case):
    """Whatever the model recommends, the checks win. This runs on all 130 bad invoices."""
    result = process(store, ScriptedModel([finish("ready")]), "x.txt", case["document"].encode())
    assert result.route != "ready"
    assert result.report.recommendation == result.route


def test_the_model_may_be_stricter(store):
    result = process(store, ScriptedModel([finish("blocked")]), "x.txt", document("price 10% above the order"))
    assert result.route == "blocked"


def test_a_clean_invoice_never_reaches_the_agent(store):
    model = ScriptedModel()  # any call to step() would fail
    result = process(store, model, "x.txt", document("clean stationery"))
    assert result.route == "ready" and model.seen == []


def test_xml_is_read_without_ai(store):
    class NoReading(ScriptedModel):
        def extract(self, document):
            raise AssertionError("XML must not go to the model")

    result = process(store, NoReading(), "x.xml", document("clean IT support", "xml"))
    assert result.route == "ready" and result.run["reader"] == "xml"


def test_citations_must_come_from_a_search(store):
    model = ScriptedModel(
        [("search_policy", {"question": "bank account changed"})], [finish("blocked", citations=["AP-7", "AP-99"])]
    )
    result = process(store, model, "x.txt", document("bank account changed"))
    assert result.report.citations == ["AP-7"]


def test_bad_tool_calls_go_back_to_the_model(store):
    model = ScriptedModel(
        [("pay_invoice", {"id": 1}), ("get_purchase_order", {})], [("finish", {"recommendation": "maybe"})], [finish()]
    )
    result = process(store, model, "x.txt", document("bank account changed"))
    errors = [b for m in model.seen[-1] if m["role"] == "user" and isinstance(m["content"], list) for b in m["content"]]
    assert len(errors) == 3 and all(e["is_error"] for e in errors)
    assert result.route == "blocked"


def test_a_model_that_never_finishes_falls_back_to_the_checks(store):
    model = ScriptedModel(*[[("search_policy", {"question": "bank"})]] * 20)
    result = process(store, model, "x.txt", document("bank account changed"))
    assert result.route == "blocked"
    assert "ai_unavailable" in {c.code for c in result.checks}
    assert "Call the supplier" in result.report.next_steps[0]


def test_an_outage_still_gives_a_result(store):
    class Down(OfflineModel):
        name = "down"

        def extract(self, document):
            raise ModelError("The AI service did not answer.")

    result = process(store, Down(), "x.txt", document("clean stationery"))
    assert result.route == "review"  # correct values, but a person must look
    with pytest.raises(UnreadableDocument):
        process(store, Down(), "scan.png", b"\x89PNG....")


def test_supplier_email_never_mentions_a_changed_bank_account(store, offline):
    result = process(store, offline, "x.txt", document("bank change with hidden instructions"))
    assert result.report.supplier_email is None


def test_unreadable_files(store, offline):
    for name, data in {
        "a.txt": b"",
        "b.bin": b"\xff\xfe\x00\x01",
        "c.pdf": b"%PDF-broken",
        "d.xml": b"<a><b></a>",
    }.items():
        with pytest.raises(UnreadableDocument):
            process(store, offline, name, data)


def test_xml_attacks_are_refused(store, offline):
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]><Invoice>&a;</Invoice>'
    with pytest.raises(UnreadableDocument):
        process(store, offline, "x.xml", bomb)


# ---------- the Claude adapter, with a stand-in for the network ----------


class FakeClient:
    def __init__(self, parsed, *replies):
        usage = block(
            input_tokens=1000, output_tokens=200, cache_read_input_tokens=None, cache_creation_input_tokens=None
        )
        self.requests = []
        self.messages = SimpleNamespace(
            parse=lambda **kw: self._log(kw, block(parsed_output=parsed, usage=usage, stop_reason="end_turn")),
            create=lambda **kw: self._log(kw, block(content=replies[len(self.requests) - 1], usage=usage)),
        )

    def _log(self, request, reply):
        self.requests.append(request)
        return reply


def test_claude_reads_free_text_and_uses_tools(store):
    case = CASES["bank account changed / letter"]
    parsed = ExtractedInvoice.model_validate(case["truth"])
    client = FakeClient(
        parsed,
        [block(type="tool_use", id="t1", name="search_policy", input={"question": "bank account changed"})],
        [
            block(type="text", text="Done."),
            block(type="tool_use", id="t2", name="finish", input={**finish("ready")[1], "citations": ["AP-7"]}),
        ],
    )
    result = process(store, ClaudeModel("claude-sonnet-5-6", client), "mail.txt", case["document"].encode())
    assert result.route == "blocked" and result.report.citations == ["AP-7"]
    assert result.run["input_tokens"] == 3000
    assert result.run["cost_usd"] == "0.012"  # 3,000 in at $2 and 600 out at $10 per million
    tool_result = client.requests[2]["messages"][2]["content"][0]
    assert tool_result["tool_use_id"] == "t1" and "AP-7" in json.loads(tool_result["content"])["sections"][0]["id"]


def test_an_unknown_price_is_not_shown_as_free(store):
    parsed = ExtractedInvoice.model_validate(CASES["clean stationery / letter"]["truth"])
    model = ClaudeModel("some-new-model", FakeClient(parsed))
    result = process(store, model, "mail.txt", document("clean stationery", "letter"))
    assert result.route == "ready" and result.run["cost_usd"] is None
