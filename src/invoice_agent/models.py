"""The data that moves through the system.

`ExtractedInvoice` is what a reader (the AI model, the text reader or the XML reader) returns: plain
strings, exactly as written on the document. `Invoice` is the clean version that the checks use. Money
is always `Decimal`, never `float`.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator


class ExtractedLine(BaseModel):
    """Empty text means the document doesn't show it. These aren't nullable because some models limit how many
    nullable fields a schema may have."""

    description: str = Field("", description="What was sold, as written")
    quantity: str = ""
    unit_price: str = Field("", description="Price for one, before VAT")
    vat_rate: str = Field("", description="VAT percentage, for example 5 or 0")
    amount: str = Field("", description="Line total before VAT")

    @field_validator("*", mode="before")
    @classmethod
    def _none_is_empty(cls, value: object) -> object:
        return "" if value is None else value


class ExtractedInvoice(BaseModel):
    """Copy values exactly as written. Use null for anything the document does not show."""

    supplier_name: str | None = None
    supplier_trn: str | None = Field(None, description="Supplier's Tax Registration Number")
    buyer_trn: str | None = Field(None, description="Customer's Tax Registration Number")
    invoice_number: str | None = None
    invoice_date: str | None = Field(None, description="As YYYY-MM-DD. UAE dates are day first")
    due_date: str | None = Field(None, description="As YYYY-MM-DD")
    po_number: str | None = Field(None, description="The customer's purchase order number")
    currency: str | None = Field(None, description="Three-letter code, for example AED")
    lines: list[ExtractedLine] = Field(default_factory=list)
    subtotal: str | None = Field(None, description="Total before VAT")
    vat_total: str | None = None
    total: str | None = Field(None, description="Total including VAT")
    iban: str | None = Field(None, description="Bank account the supplier asks to be paid into")


class Line(BaseModel):
    description: str = ""
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    vat_rate: Decimal | None = None
    amount: Decimal | None = None


class Invoice(BaseModel):
    supplier_name: str | None = None
    supplier_trn: str | None = None
    buyer_trn: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: str | None = None
    currency: str | None = None
    lines: list[Line] = Field(default_factory=list)
    subtotal: Decimal | None = None
    vat_total: Decimal | None = None
    total: Decimal | None = None
    iban: str | None = None


class Level(StrEnum):
    PASS = "pass"  # noqa: S105
    REVIEW = "review"
    BLOCK = "block"


class Route(StrEnum):
    """Where an invoice goes next. A person approves in every case."""

    READY = "ready"
    REVIEW = "review"
    BLOCKED = "blocked"


ROUTE_ORDER = {Route.READY: 0, Route.REVIEW: 1, Route.BLOCKED: 2}


class Check(BaseModel):
    code: str
    level: Level
    title: str
    detail: str
    policy: str | None = None


class Vendor(BaseModel):
    id: str
    name: str
    name_ar: str | None = None
    trn: str
    iban: str
    email: str
    zero_rated: bool = False


class PurchaseOrderLine(BaseModel):
    description: str
    unit_price: Decimal
    ordered: Decimal
    received: Decimal
    invoiced: Decimal = Decimal(0)


class PurchaseOrder(BaseModel):
    number: str
    vendor_id: str
    status: str = "open"
    lines: list[PurchaseOrderLine]


class PastInvoice(BaseModel):
    """An invoice already in the system, as the duplicate check sees it."""

    id: str
    vendor_trn: str | None
    invoice_number: str | None
    invoice_date: date | None
    total: Decimal | None
    status: str


# ---------- turning written values into clean ones ----------

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")


def latin_digits(value: str) -> str:
    """Arabic-Indic digits and separators as Latin ones, without invisible direction marks."""
    return "".join(c for c in value.translate(_DIGITS) if unicodedata.category(c) != "Cf")


def parse_money(value: str | None) -> Decimal | None:
    """'AED 1,250.50' or '١٬٢٥٠٫٥٠' as Decimal. None when it isn't clearly one number."""
    if value is None:
        return None
    numbers = re.findall(r"-?\d[\d,]*(?:\.\d+)?", latin_digits(value))
    if len(numbers) != 1:
        return None
    try:
        return Decimal(numbers[0].replace(",", ""))
    except InvalidOperation:
        return None


_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %B %Y", "%d %b %Y", "%d-%b-%Y")


def parse_date(value: str | None) -> date | None:
    """Dates as written in the UAE: day first, unless the year comes first."""
    if not value:
        return None
    text = latin_digits(value).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def clean_code(value: str | None) -> str | None:
    """Upper case with no spaces, for IBANs, currencies and PO numbers."""
    text = re.sub(r"\s+", "", latin_digits(value or "")).upper()
    return text or None


def clean_trn(value: str | None) -> str | None:
    return re.sub(r"[\s-]", "", latin_digits(value or "")) or None


def clean_text(value: str | None) -> str | None:
    return re.sub(r"\s+", " ", value or "").strip() or None


def same_number(value: str | None) -> str | None:
    """Invoice numbers compared without punctuation or case, so INV-0012 equals inv 0012."""
    return re.sub(r"[\W_]", "", latin_digits(value or "")).upper() or None


def normalize(raw: ExtractedInvoice) -> Invoice:
    return Invoice(
        supplier_name=clean_text(raw.supplier_name),
        supplier_trn=clean_trn(raw.supplier_trn),
        buyer_trn=clean_trn(raw.buyer_trn),
        invoice_number=clean_text(latin_digits(raw.invoice_number or "")),
        invoice_date=parse_date(raw.invoice_date),
        due_date=parse_date(raw.due_date),
        po_number=clean_code(raw.po_number),
        currency=clean_code(raw.currency),
        lines=[
            Line(
                description=clean_text(line.description) or "",
                quantity=parse_money(line.quantity),
                unit_price=parse_money(line.unit_price),
                vat_rate=parse_money(line.vat_rate),
                amount=parse_money(line.amount),
            )
            for line in raw.lines
        ],
        subtotal=parse_money(raw.subtotal),
        vat_total=parse_money(raw.vat_total),
        total=parse_money(raw.total),
        iban=clean_code(raw.iban),
    )
