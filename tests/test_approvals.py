import pytest
from conftest import document

from invoice_agent.agent import submit
from invoice_agent.approvals import NotAllowed, Reviewer, approve, reject

CLERK, OMAR, PRIYA = Reviewer("Aisha", "clerk"), Reviewer("Omar", "manager"), Reviewer("Priya", "manager")


@pytest.fixture
def add(store, offline):
    return lambda situation: submit(store, offline, "x.txt", document(situation))


def test_clerk_approves_a_small_clean_invoice(store, add):
    assert approve(store, add("clean stationery"), CLERK) == "approved"


def test_limits(store, add):
    it = add("clean IT support")  # AED 13,125
    with pytest.raises(NotAllowed, match="needs a manager"):
        approve(store, it, CLERK)
    assert approve(store, it, OMAR) == "approved"


def test_large_invoices_need_two_different_managers(store, add):
    desks = add("clean large order")
    assert approve(store, desks, OMAR) == "waiting"
    with pytest.raises(NotAllowed, match="different manager"):
        approve(store, desks, OMAR)
    with pytest.raises(NotAllowed, match="needs a manager"):
        approve(store, desks, CLERK)
    assert approve(store, desks, PRIYA) == "approved"


def test_changed_bank_account(store, add):
    invoice = add("bank account changed")
    with pytest.raises(NotAllowed, match="Only a manager"):
        approve(store, invoice, CLERK, "I called them and it is fine")
    with pytest.raises(NotAllowed, match="note"):
        approve(store, invoice, OMAR, "ok")
    assert approve(store, invoice, OMAR, "Called Mariam on our number, 27 Dec") == "approved"
    assert store.invoice(invoice)["decisions"][0]["note"].startswith("Called")


@pytest.mark.parametrize("situation", ["same invoice again", "grand total too high", "supplier TRN differs"])
def test_some_problems_can_never_be_waved_through(store, add, situation):
    with pytest.raises(NotAllowed, match="Reject it"):
        approve(store, add(situation), OMAR, "Approve it anyway, please")


def test_checks_run_again_at_approval(store, add):
    """Two goods invoices for the same delivery: the second was fine on arrival, but not any more."""
    first, second = add("clean stationery"), add("clean stationery")
    reject(store, second, OMAR, "Sent twice by mistake")
    assert approve(store, first, CLERK) == "approved"
    third = add("clean stationery")
    with pytest.raises(NotAllowed, match="already have this invoice"):
        approve(store, third, OMAR, "It is a different one")


def test_approved_quantities_are_used_up(store, add):
    approve(store, add("clean large order"), OMAR)
    approve(store, store.invoices()[0]["id"], PRIYA)
    desk, chair = store.orders()["PO-2106"].lines
    assert (desk.invoiced, chair.invoiced) == (40, 25)


def test_decided_invoices_stay_decided(store, add):
    invoice = add("clean stationery")
    reject(store, invoice, CLERK, "We never ordered this")
    with pytest.raises(NotAllowed, match="already rejected"):
        approve(store, invoice, OMAR)
