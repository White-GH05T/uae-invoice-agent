"""Turning a document into an `ExtractedInvoice` without AI.

* XML e-invoices are structured, so they are read directly and never need a model.
* Text and PDF invoices that label their fields are read with patterns. This is what the offline mode uses.
  It doesn't guess: what it can't find stays empty, and the checks then send the invoice to a person.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

from defusedxml import ElementTree

from .models import ExtractedInvoice, ExtractedLine, latin_digits

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 20
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


class UnreadableDocument(ValueError):
    """The file can't be read. The message is shown to the person who sent it."""


@dataclass
class Document:
    """One uploaded file. `text` is empty for images and scanned PDFs."""

    filename: str
    kind: str  # xml, pdf, image or text
    data: bytes
    text: str = ""
    media_type: str = "text/plain"


def open_document(filename: str, data: bytes) -> Document:
    if not data:
        raise UnreadableDocument("The file is empty.")
    if len(data) > MAX_BYTES:
        raise UnreadableDocument("The file is larger than 5 MB.")
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if data[:5] == b"%PDF-":
        return Document(filename, "pdf", data, _pdf_text(data), "application/pdf")
    if suffix in IMAGE_TYPES:
        return Document(filename, "image", data, "", IMAGE_TYPES[suffix])
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UnreadableDocument("Use a PDF, an image, an XML e-invoice or a UTF-8 text file.") from None
    if "\x00" in text:
        raise UnreadableDocument("Use a PDF, an image, an XML e-invoice or a UTF-8 text file.")
    if text.lstrip().startswith("<"):
        return Document(filename, "xml", data, text, "application/xml")
    return Document(filename, "text", data, text)


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        pages = PdfReader(io.BytesIO(data)).pages
        if len(pages) > MAX_PAGES:
            raise UnreadableDocument(f"The PDF has more than {MAX_PAGES} pages.")
        return "\n".join(page.extract_text() or "" for page in pages)
    except UnreadableDocument:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError) as err:
        raise UnreadableDocument("The PDF is damaged or protected.") from err


# ---------- XML e-invoices (UBL 2.1, the syntax behind Peppol invoices) ----------

_NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}


def read_xml(text: str) -> ExtractedInvoice:
    """Reads the fields we need from a UBL invoice. It does not validate the file against the PINT AE rules."""
    try:
        root = ElementTree.fromstring(text.encode())
    except Exception as err:  # malformed XML, or entities and DTDs that defusedxml refuses
        raise UnreadableDocument("The XML file is not a valid invoice.") from err
    if not root.tag.endswith("}Invoice"):
        raise UnreadableDocument("The XML file is not a UBL invoice.")

    def get(path: str, node=root) -> str | None:
        found = node.find(path, _NS)
        return found.text.strip() if found is not None and found.text else None

    party = "cac:{}/cac:Party/"
    lines = []
    for line in root.findall("cac:InvoiceLine", _NS):
        lines.append(
            ExtractedLine(
                description=get("cac:Item/cbc:Name", line) or get("cac:Item/cbc:Description", line),
                quantity=get("cbc:InvoicedQuantity", line),
                unit_price=get("cac:Price/cbc:PriceAmount", line),
                vat_rate=get("cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", line),
                amount=get("cbc:LineExtensionAmount", line),
            )
        )
    supplier, customer = party.format("AccountingSupplierParty"), party.format("AccountingCustomerParty")
    return ExtractedInvoice(
        supplier_name=get(supplier + "cac:PartyLegalEntity/cbc:RegistrationName")
        or get(supplier + "cac:PartyName/cbc:Name"),
        supplier_trn=get(supplier + "cac:PartyTaxScheme/cbc:CompanyID"),
        buyer_trn=get(customer + "cac:PartyTaxScheme/cbc:CompanyID"),
        invoice_number=get("cbc:ID"),
        invoice_date=get("cbc:IssueDate"),
        due_date=get("cbc:DueDate"),
        po_number=get("cac:OrderReference/cbc:ID"),
        currency=get("cbc:DocumentCurrencyCode"),
        lines=lines,
        subtotal=get("cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount"),
        vat_total=get("cac:TaxTotal/cbc:TaxAmount"),
        total=get("cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount"),
        iban=get("cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID"),
    )


# ---------- labelled text, in English and Arabic ----------

_LABELS: dict[str, str] = {
    "supplier_name": r"supplier|from|seller|المورد|البائع",
    "supplier_trn": r"(?:supplier )?(?:trn|tax registration (?:no|number))|الرقم الضريبي للمورد",
    "buyer_trn": r"(?:customer|buyer|bill to|your) trn|الرقم الضريبي للعميل",
    "invoice_number": r"(?:tax )?invoice (?:no|number|#)|رقم الفاتورة",
    "invoice_date": r"(?:invoice )?date|تاريخ الفاتورة",
    "due_date": r"due(?: date)?|payment due|تاريخ الاستحقاق",
    "po_number": r"(?:your )?(?:po|purchase order)(?: no| number| ref)?|رقم أمر الشراء",
    "currency": r"currency|العملة",
    "subtotal": r"sub-?total|total (?:before|excl\.?(?:uding)?) vat|net|المجموع قبل الضريبة",
    "vat_total": r"(?:total )?vat(?: amount| total)?(?: \(?\d+%\)?)?|مبلغ الضريبة",
    "total": r"(?:grand |invoice )?total(?: due| incl\.?(?:uding)? vat)?|amount due|الإجمالي",
    "iban": r"iban|رقم الآيبان",
}
_FIELD = {name: re.compile(rf"^(?:{label})\.?\s*[:：]\s*(.+)$", re.IGNORECASE) for name, label in _LABELS.items()}


def read_text(text: str) -> ExtractedInvoice:
    """Reads 'Label: value' lines and item rows split by '|'."""
    values: dict[str, str] = {}
    lines: list[ExtractedLine] = []
    for raw in latin_digits(text).splitlines():
        row = raw.strip()
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) == 5 and re.search(r"\d", cells[1]) and re.search(r"\d", cells[4]):
            lines.append(
                ExtractedLine(
                    description=cells[0], quantity=cells[1], unit_price=cells[2], vat_rate=cells[3], amount=cells[4]
                )
            )
            continue
        # a line may hold several fields: "Invoice No: 12 | Date: 2026-12-01"
        for part in cells:
            for name, pattern in _FIELD.items():
                found = pattern.match(part)
                if found and name not in values:
                    values[name] = found.group(1).strip()
                    break
    if "currency" not in values and re.search(r"\bAED\b|درهم", text):
        values["currency"] = "AED"
    return ExtractedInvoice(lines=lines, **values)
