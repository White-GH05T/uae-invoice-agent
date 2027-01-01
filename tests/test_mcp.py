"""Talks to the MCP server with a real MCP client, in-process and as a separate program."""

import asyncio
import json
import os
import sys

from conftest import document
from mcp import Client, StdioServerParameters

from invoice_agent.agent import submit
from invoice_agent.mcp_server import create_server


def run(server, work):
    async def go():
        async with Client(server) as client:
            return await work(client)

    return asyncio.run(go())


def data(result):
    return json.loads(result.content[0].text)


def test_only_read_only_tools(store, offline):
    async def work(client):
        return (await client.list_tools()).tools

    tools = run(create_server(store, offline), work)
    assert {t.name for t in tools} == {
        "get_supplier", "get_purchase_order", "search_policy", "list_waiting_invoices", "check_invoice",
    }  # fmt: skip
    assert all(t.annotations.read_only_hint for t in tools)


def test_looking_things_up(store, offline):
    submit(store, offline, "x.txt", document("bank account changed"))

    async def work(client):
        return (
            data(await client.call_tool("get_supplier", {"name_or_trn": "Blue Dhow Logistics"})),
            data(await client.call_tool("search_policy", {"question": "The supplier changed their bank account"})),
            data(await client.call_tool("list_waiting_invoices", {})),
            data(await client.call_tool("check_invoice", {"text": document("VAT too high, total agrees").decode()})),
            data(await client.call_tool("check_invoice", {"text": ""})),
        )

    supplier, policy, waiting, checked, empty = run(create_server(store, offline), work)
    assert supplier["found"] and "iban" not in supplier and len(supplier["iban_ends_with"]) == 4
    assert policy["sections"][0]["id"] == "AP-7"
    assert waiting["invoices"][0]["problems"] == ["The bank account has changed"]
    assert checked["route"] == "blocked" and checked["invoice"]["iban"].startswith("ends with")
    assert empty == {"error": "The file is empty."}
    assert len(store.invoices()) == 1, "checking doesn't save anything"


def test_as_a_separate_program(tmp_path):
    env = {**os.environ, "DATABASE": str(tmp_path / "test.db"), "INVOICE_AGENT_MODEL": "offline"}
    params = StdioServerParameters(command=sys.executable, args=["-m", "invoice_agent.cli", "mcp"], env=env)

    async def work(client):
        return data(await client.call_tool("get_purchase_order", {"number": "po-2101"}))

    assert run(params, work)["vendor_id"] == "V-01"
