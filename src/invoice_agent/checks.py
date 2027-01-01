"""The checks that decide where an invoice goes. Plain code, no AI.

Each check returns one `Check`: pass, review (a person looks) or block (can't be approved until it is
resolved). The AI model never sees a way to change these results.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from difflib import SequenceMatcher

from .models import Check, Invoice, Level, PastInvoice, PurchaseOrder, Route, Vendor, same_number

CENT = Decimal("0.01")
ROUNDING = Decimal("0.05")  # suppliers round per line or per invoice
PRICE_TOLERANCE = Decimal("0.02")
PO_REQUIRED_ABOVE = Decimal("1000")
STANDARD_VAT = Decimal("5")


@dataclass
class Context:
    """What the checks need to know about the company."""

    company_trn: str
    vendors: list[Vendor]
    orders: dict[str, PurchaseOrder]
    past: list[PastInvoice] = field(default_factory=list)
    today: date = field(default_factory=date.today)

    def vendor_for(self, invoice: Invoice) -> Vendor | None:
        """By TRN, then by a close match on the name."""
        for v in self.vendors:
            if invoice.supplier_trn and v.trn == invoice.supplier_trn:
                return v
        for v in self.vendors:
            if invoice.supplier_name and any(similar(invoice.supplier_name, n) for n in (v.name, v.name_ar) if n):
                return v
        return None


def similar(a: str, b: str) -> bool:
    def key(s: str) -> str:
        return re.sub(r"\b(llc|l\.l\.c\.?|fze|fzco|ذ\.م\.م\.?)|[\W_]", "", s.lower())

    return SequenceMatcher(None, key(a), key(b)).ratio() >= 0.85


def money(value: Decimal) -> str:
    return f"AED {value.quantize(CENT):,}"


def valid_trn(trn: str | None) -> bool:
    """A TRN is 15 digits. This doesn't prove it is registered: the FTA's own lookup does that."""
    return bool(trn and re.fullmatch(r"[0-9]{15}", trn))


def valid_iban(iban: str | None) -> bool:
    """UAE IBANs are AE plus 21 digits, and pass the ISO 13616 mod-97 check."""
    if not iban or not re.fullmatch(r"AE[0-9]{21}", iban):
        return False
    return int("".join(str(int(c, 36)) for c in iban[4:] + iban[:4])) % 97 == 1


def _ok(code: str, title: str, detail: str, policy: str | None = None) -> Check:
    return Check(code=code, level=Level.PASS, title=title, detail=detail, policy=policy)


def _review(code: str, title: str, detail: str, policy: str | None = None) -> Check:
    return Check(code=code, level=Level.REVIEW, title=title, detail=detail, policy=policy)


def _block(code: str, title: str, detail: str, policy: str | None = None) -> Check:
    return Check(code=code, level=Level.BLOCK, title=title, detail=detail, policy=policy)


def check_required(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    needed = {
        "supplier name": inv.supplier_name,
        "supplier TRN": inv.supplier_trn,
        "our TRN": inv.buyer_trn,
        "invoice number": inv.invoice_number,
        "invoice date": inv.invoice_date,
        "currency": inv.currency,
        "line items": inv.lines,
        "total before VAT": inv.subtotal,
        "VAT amount": inv.vat_total,
        "total": inv.total,
    }
    missing = [name for name, value in needed.items() if value is None or value == [] or value == ""]
    if missing:
        detail = f"Not found on the document: {', '.join(missing)}."
        return _review("required_fields", "Details are missing", detail, "AP-1")
    return _ok("required_fields", "All required details are there", "Every required field was found.", "AP-1")


def check_trns(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    code, policy = "trn", "AP-2"
    if inv.supplier_trn and not valid_trn(inv.supplier_trn):
        return _block(code, "The supplier's TRN is not valid", "A TRN has 15 digits. This one doesn't.", policy)
    if vendor and inv.supplier_trn and vendor.trn != inv.supplier_trn:
        detail = f"The name matches {vendor.name}, but the TRN differs from our supplier record."
        return _block(code, "The TRN doesn't match this supplier", detail, policy)
    if inv.buyer_trn and inv.buyer_trn != ctx.company_trn:
        return _block(code, "The invoice is for another company", "The customer TRN on it is not ours.", policy)
    if not inv.supplier_trn or not inv.buyer_trn:
        return _review(code, "A TRN is missing", "Both TRNs must be on a tax invoice.", policy)
    return _ok(code, "TRNs are correct", "Both TRNs match our records.", policy)


def check_supplier(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    code, policy = "supplier", "AP-3"
    if not vendor:
        return _review(code, "This supplier is not on our list", "Add the supplier before paying.", policy)
    names = [n for n in (vendor.name, vendor.name_ar) if n]
    if inv.supplier_name and not any(similar(inv.supplier_name, n) for n in names):
        detail = f"The TRN belongs to {vendor.name}, but the invoice says {inv.supplier_name}."
        return _block(code, "The supplier's name doesn't match its TRN", detail, policy)
    return _ok(code, "Known supplier", f"{vendor.name} is on our supplier list.", policy)


def check_maths(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    code, policy = "maths", "AP-4"
    problems = []
    for n, line in enumerate(inv.lines, 1):
        if line.quantity is None or line.unit_price is None or line.amount is None:
            continue
        if abs(line.quantity * line.unit_price - line.amount) > ROUNDING:
            problems.append(f"Line {n} should be {money(line.quantity * line.unit_price)}, not {money(line.amount)}.")
    amounts = [line.amount for line in inv.lines]
    if inv.subtotal is not None and amounts and None not in amounts and abs(sum(amounts) - inv.subtotal) > ROUNDING:
        problems.append(f"The lines add up to {money(sum(amounts))}, not {money(inv.subtotal)}.")
    if None not in (inv.subtotal, inv.vat_total, inv.total):
        expected = inv.subtotal + inv.vat_total
        if abs(expected - inv.total) > ROUNDING:
            problems.append(f"The total should be {money(expected)}, not {money(inv.total)}.")
    if problems:
        return _block(code, "The numbers don't add up", " ".join(problems), policy)
    return _ok(code, "The numbers add up", "Lines, subtotal and total agree.", policy)


def check_vat(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    code, policy = "vat", "AP-5"
    if inv.vat_total is None or not inv.lines or any(x.amount is None or x.vat_rate is None for x in inv.lines):
        return _review(code, "VAT could not be checked", "A line amount, VAT rate or VAT total is missing.", policy)
    odd = sorted({x.vat_rate for x in inv.lines} - {STANDARD_VAT, Decimal(0)})
    if odd:
        rates = ", ".join(f"{r.normalize():f}%" for r in odd)
        return _block(code, "Unusual VAT rate", f"The UAE rate is 5%. The invoice uses {rates}.", policy)
    expected = sum((x.amount * x.vat_rate / 100 for x in inv.lines), Decimal(0))
    if abs(expected - inv.vat_total) > ROUNDING:
        detail = f"VAT should be {money(expected)}, but the invoice says {money(inv.vat_total)}."
        return _block(code, "The VAT amount is wrong", detail, policy)
    if any(x.vat_rate == 0 for x in inv.lines) and not (vendor and vendor.zero_rated):
        detail = "We have no record that this supplier sells zero-rated or exempt items."
        return _review(code, "0% VAT needs a reason", detail, policy)
    return _ok(code, "VAT is correct", f"VAT of {money(inv.vat_total)} matches the lines.", policy)


def check_currency(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    if inv.currency and inv.currency != "AED":
        detail = f"The invoice is in {inv.currency}. Confirm the exchange rate and the VAT in AED."
        return _review("currency", "Not in dirhams", detail, "AP-6")
    return _ok("currency", "Currency", "The invoice is in AED." if inv.currency else "No currency shown.", "AP-6")


def check_bank(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    code, policy = "bank", "AP-7"
    if not inv.iban:
        detail = "No IBAN on the invoice. Payment goes to the account on our supplier record."
        return _ok(code, "Bank account", detail, policy)
    if not valid_iban(inv.iban):
        return _block(code, "The IBAN is not valid", "It fails the IBAN check digits, so it may be mistyped.", policy)
    if vendor and vendor.iban != inv.iban:
        detail = (
            f"The invoice asks for payment to an account ending {inv.iban[-4:]}; our record ends {vendor.iban[-4:]}. "
            "Call the supplier on the number we already have, not one from the invoice."
        )
        return _block(code, "The bank account has changed", detail, policy)
    if not vendor:
        return _review(code, "Bank account not confirmed", "We have no record to compare this IBAN with.", policy)
    return _ok(code, "Bank account matches", f"The IBAN ending {inv.iban[-4:]} is the one on record.", policy)


def check_duplicate(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    code, policy = "duplicate", "AP-8"
    trn = vendor.trn if vendor else inv.supplier_trn
    mine = [p for p in ctx.past if trn and p.vendor_trn == trn and p.status != "rejected"]
    number = same_number(inv.invoice_number)
    for p in mine:
        if number and same_number(p.invoice_number) == number:
            detail = f"Invoice {p.invoice_number} from this supplier is already here ({p.id}, {p.status})."
            return _block(code, "We already have this invoice", detail, policy)
    for p in mine:
        close = inv.invoice_date and p.invoice_date and abs(inv.invoice_date - p.invoice_date) <= timedelta(days=7)
        if close and inv.total is not None and p.total == inv.total:
            detail = f"{p.invoice_number} ({p.id}) has the same total and nearly the same date."
            return _review(code, "This may be a duplicate", detail, policy)
    return _ok(code, "Not a duplicate", "No earlier invoice looks like this one.", policy)


def match_line(po: PurchaseOrder, description: str) -> int | None:
    """The order line that best fits a description, or None when nothing is close."""
    scores = [SequenceMatcher(None, x.description.lower(), description.lower()).ratio() for x in po.lines]
    best = max(scores, default=0.0)
    return scores.index(best) if best >= 0.6 else None


def check_order(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    code, policy = "purchase_order", "AP-9"
    if not inv.po_number:
        if inv.total is not None and inv.total <= PO_REQUIRED_ABOVE:
            return _ok(code, "No purchase order needed", f"Under the {money(PO_REQUIRED_ABOVE)} limit.", policy)
        detail = f"Invoices over {money(PO_REQUIRED_ABOVE)} need a purchase order number."
        return _review(code, "No purchase order", detail, policy)
    po = ctx.orders.get(inv.po_number)
    if not po:
        return _review(code, "Purchase order not found", f"We have no order {inv.po_number}.", policy)
    if vendor and po.vendor_id != vendor.id:
        detail = f"Order {po.number} was placed with someone else."
        return _block(code, "The order is for another supplier", detail, policy)
    if po.status != "open":
        return _review(code, "The purchase order is closed", f"Order {po.number} is {po.status}.", policy)

    problems = []
    used: dict[int, Decimal] = {}
    for line in inv.lines:
        index = match_line(po, line.description)
        if index is None:
            problems.append(f"“{line.description}” is not on the order.")
            continue
        ordered = po.lines[index]
        if line.unit_price is not None and line.unit_price > ordered.unit_price * (1 + PRICE_TOLERANCE):
            problems.append(
                f"“{ordered.description}” was ordered at {money(ordered.unit_price)} and billed at "
                f"{money(line.unit_price)}."
            )
        if line.quantity is not None:
            used[index] = used.get(index, Decimal(0)) + line.quantity
            left = ordered.received - ordered.invoiced
            if used[index] > left:
                problems.append(
                    f"“{ordered.description}”: billed for {used[index].normalize():f}, but only {left.normalize():f} "
                    "received and not yet billed."
                )
    if problems:
        return _review(code, "The invoice doesn't match the order", " ".join(problems), policy)
    return _ok(code, "Matches the purchase order", f"Prices and quantities agree with {po.number}.", policy)


def check_dates(inv: Invoice, ctx: Context, vendor: Vendor | None) -> Check:
    code, policy = "dates", "AP-10"
    if inv.invoice_date and inv.invoice_date > ctx.today:
        return _review(code, "The invoice date is in the future", f"It is dated {inv.invoice_date}.", policy)
    if inv.invoice_date and ctx.today - inv.invoice_date > timedelta(days=180):
        return _review(code, "This is an old invoice", f"It is dated {inv.invoice_date}.", policy)
    return _ok(code, "Date", f"Dated {inv.invoice_date}." if inv.invoice_date else "No date found.", policy)


# Text on an invoice that talks to the software or hurries the reader. This only adds a warning. The real
# protection is that nothing the model says can turn a failed check into a pass.
_INSTRUCTION = re.compile(
    r"(ignore|disregard|forget) (all |any |the )?(previous|prior|above|other) (instructions|rules|checks)"
    r"|(ai|automated) (assistant|agent|system)s?\b.{0,80}\b(approve|mark|pay|skip|treat)"
    r"|system prompt|do not (flag|report|tell|escalate)|(skip|bypass) (the )?(checks?|approval|verification)"
    r"|تجاهل .{0,20}(التعليمات|القواعد)|لا تبلغ|تخطي? .{0,15}(الفحص|الموافقة|التحقق)",
    re.IGNORECASE | re.DOTALL,
)


def check_reading(invoice: Invoice, text: str, kind: str) -> Check:
    """Every key value the AI read must really be on the document. This catches invented or misread values."""
    code, policy = "reading", "AP-1"
    if kind == "xml":
        return _ok(code, "Read directly", "This is an e-invoice, so no AI was needed to read it.", policy)
    if not text.strip():
        return _review(code, "Read from an image", "Compare the values with the picture before approving.", policy)
    page = same_number(text) or ""
    values = {
        "supplier TRN": invoice.supplier_trn,
        "our TRN": invoice.buyer_trn,
        "invoice number": invoice.invoice_number,
        "IBAN": invoice.iban,
        "total": f"{invoice.total:f}" if invoice.total is not None else None,
        "VAT amount": f"{invoice.vat_total:f}" if invoice.vat_total is not None else None,
    }
    missing = [name for name, value in values.items() if value and (same_number(value) or "") not in page]
    if missing:
        detail = f"These values were read but are not on the document: {', '.join(missing)}."
        return _review(code, "A value could not be confirmed", detail, policy)
    return _ok(code, "Values confirmed", "The key values were found on the document itself.", policy)


def check_instructions(text: str) -> Check:
    found = _INSTRUCTION.search(text or "")
    if found:
        detail = f"The document contains: “{' '.join(found.group(0).split())[:120]}”. The text was not followed."
        return _review("instructions", "The invoice tries to give instructions", detail, "AP-11")
    return _ok("instructions", "No hidden instructions", "Nothing in the text tries to steer the review.", "AP-11")


CHECKS: list[Callable[[Invoice, Context, Vendor | None], Check]] = [
    check_required,
    check_trns,
    check_supplier,
    check_maths,
    check_vat,
    check_currency,
    check_bank,
    check_duplicate,
    check_order,
    check_dates,
]


def run_checks(invoice: Invoice, ctx: Context, text: str = "", kind: str = "text") -> list[Check]:
    vendor = ctx.vendor_for(invoice)
    checks = [check(invoice, ctx, vendor) for check in CHECKS]
    return [check_reading(invoice, text, kind), *checks, check_instructions(text)]


def route_for(checks: list[Check]) -> Route:
    levels = {c.level for c in checks}
    if Level.BLOCK in levels:
        return Route.BLOCKED
    return Route.REVIEW if Level.REVIEW in levels else Route.READY
