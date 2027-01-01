"""What the agent and the MCP server can look up. Everything here only reads; nothing approves, pays or sends."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, ValidationError

from .models import same_number
from .policy import default_search
from .store import Store


class SupplierQuery(BaseModel):
    name_or_trn: str = Field(min_length=2, max_length=200, description="Supplier's name or 15-digit TRN")


class OrderQuery(BaseModel):
    number: str = Field(min_length=2, max_length=40, description="Purchase order number, for example PO-2101")


class PolicyQuery(BaseModel):
    question: str = Field(min_length=2, max_length=500, description="A question in English or Arabic")


def get_supplier(store: Store, q: SupplierQuery) -> dict[str, Any]:
    """Find a supplier in our records, with the last invoices we received from them. Bank accounts are masked."""
    from .checks import Context
    from .models import Invoice

    key = q.name_or_trn.strip()
    vendor = Context("", store.vendors(), {}).vendor_for(Invoice(supplier_name=key, supplier_trn=same_number(key)))
    if not vendor:
        return {"found": False}
    past = [p for p in store.past() if p.vendor_trn == vendor.trn][-5:]
    return {
        "found": True,
        "name": vendor.name,
        "trn": vendor.trn,
        "iban_ends_with": vendor.iban[-4:],
        "sells_zero_rated": vendor.zero_rated,
        "past_invoices": [p.model_dump(mode="json", exclude={"vendor_trn"}) for p in past],
    }


def get_purchase_order(store: Store, q: OrderQuery) -> dict[str, Any]:
    """Look up a purchase order: what was ordered, received and already billed."""
    order = store.orders().get(q.number.strip().upper())
    return {"found": True, **order.model_dump(mode="json")} if order else {"found": False}


def search_policy(store: Store, q: PolicyQuery) -> dict[str, Any]:
    """Search the accounts payable policy. Returns sections with an id to cite."""
    hits = default_search().search(q.question)
    return {"sections": [{"id": h.section.id, "title": h.section.title, "text": h.section.text} for h in hits]}


LOOKUPS = {
    "get_supplier": (SupplierQuery, get_supplier),
    "get_purchase_order": (OrderQuery, get_purchase_order),
    "search_policy": (PolicyQuery, search_policy),
}


def definitions() -> list[dict[str, Any]]:
    return [
        {"name": name, "description": fn.__doc__, "input_schema": schema.model_json_schema()}
        for name, (schema, fn) in LOOKUPS.items()
    ]


class ToolError(ValueError):
    """Goes back to the model so it can correct its call."""


def call(store: Store, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name not in LOOKUPS:
        raise ToolError(f"There is no tool called {name}.")
    schema, fn = LOOKUPS[name]
    try:
        query = schema.model_validate(arguments)
    except ValidationError as err:
        raise ToolError(f"Wrong input: {err.errors()[0]['msg']}") from err
    return fn(store, query)
