"""Loan reversals and atomic payment-method replacements for Provisional Receipts."""
import json
import math
from dataclasses import dataclass

import frappe
from frappe.utils import flt, get_datetime, getdate, now_datetime, today

from pawnshop_management.pawnshop_management.jewelry_interest import resolve_rate
from pawnshop_management.pawnshop_management.non_jewelry_interest import historical_rate


RENEWALS = ("Renewal", "Renewal w/ Amortization")
LOAN_TYPES = RENEWALS + ("Redemption", "Amortization", "Interest Payment")
TICKETS = {
    "Pawn Ticket Jewelry": ("jewelry_items", "Jewelry Items", "Jewelry Batch", "Jewelry List"),
    "Pawn Ticket Non Jewelry": ("non_jewelry_items", "Non Jewelry Items", "Non Jewelry Batch", "Non Jewelry List"),
}
# Identity, rather than a client-supplied boolean flag, authorizes preserving effects.
_PAYMENT_REPLACEMENT = object()


def is_payment_replacement(doc):
    return (getattr(doc, "flags", None) or {}).get("pr_payment_replacement") is _PAYMENT_REPLACEMENT


def restore_fetched_fields(doc, source):
    # Frappe refetches these from the now-transacted PT during insert/cancel.
    # A payment correction must retain the original receipt's financial figures.
    for field in doc.meta.fields:
        if field.get("fetch_from"):
            doc.set(field.fieldname, source.get(field.fieldname))


def prepare_payment_replacement(doc):
    if is_payment_replacement(doc):
        restore_fetched_fields(doc, doc.flags.pr_payment_source)


def cancellation_context(doc):
    return json.loads(doc.get("cancellation_context") or "{}")


def cancellation_block(doc):
    if frappe.session.user == "Administrator":
        return None
    if not doc.date_issued or getdate(doc.date_issued) != getdate(today()):
        return "Provisional Receipts can only be cancelled on their issue date."
    report = frappe.db.exists("Cash Position Report", {
        "branch": doc.branch, "date": doc.date_issued, "docstatus": 1,
    })
    if report:
        return "Cannot cancel this Provisional Receipt: submitted Cash Position Report {} already exists for this branch and date.".format(report)


def validate_cancellation_policy(doc):
    reason = cancellation_block(doc)
    if reason:
        frappe.throw(reason)


@frappe.whitelist()
def get_cancellation_access(name):
    doc = frappe.get_doc("Provisional Receipt", name)
    doc.check_permission("read")
    reason = cancellation_block(doc)
    return {"allowed": doc.docstatus == 1 and not reason, "reason": reason}


def lock_ticket(doctype, name):
    if doctype not in TICKETS or not name:
        frappe.throw("A valid Jewelry or Non Jewelry Pawn Ticket is required.")
    return frappe.get_doc(doctype, name, for_update=True)


def receipt_chain(doc):
    chain = [doc]
    while chain[-1].get("amended_from"):
        name = chain[-1].amended_from
        if name in {row.name for row in chain}:
            frappe.throw("Invalid Provisional Receipt amendment chain.")
        chain.append(frappe.get_doc("Provisional Receipt", name))
    return chain


def effective_time(doc):
    context = cancellation_context(doc)
    return get_datetime(context.get("effective_time") or receipt_chain(doc)[-1].creation)


def prepare_submission(doc):
    if is_payment_replacement(doc):
        return
    # Never trust a snapshot supplied by a browser or copied from an amendment.
    doc.cancellation_context = None
    if doc.transaction_type not in LOAN_TYPES:
        return
    if doc.amended_from:
        source = frappe.get_doc("Provisional Receipt", doc.amended_from)
        if source.docstatus != 2 or not cancellation_context(source).get("reversed"):
            frappe.throw("This older cancelled receipt has no confirmed loan reversal. Review its Pawn Ticket before creating an amendment.")
    ticket = lock_ticket(doc.pawn_ticket_type, doc.pawn_ticket_no)
    if ticket.docstatus != 1 or ticket.workflow_state not in ("Active", "Expired", "Returned"):
        frappe.throw("Pawn Ticket {} must be submitted and Active, Expired or Returned.".format(ticket.name))
    if abs(flt(doc.principal_amount) - flt(ticket.desired_principal)) > 0.005:
        frappe.throw("The ticket principal changed. Refresh the receipt before submitting.")
    if doc.transaction_type in ("Amortization", "Renewal w/ Amortization"):
        amount = flt(doc.additional_amortization)
        if not math.isfinite(amount) or amount <= 0 or amount > flt(ticket.desired_principal):
            frappe.throw("Amortization must be positive and cannot exceed the remaining principal.")
    rate = resolve_rate(ticket) if ticket.doctype == "Pawn Ticket Jewelry" else historical_rate(ticket)
    # Persist a historical rate before a full amortization can reduce interest to zero.
    frappe.db.set_value(ticket.doctype, ticket.name, "interest_rate", rate, update_modified=False)
    item_field, item_type, _, _ = TICKETS[ticket.doctype]
    items = []
    for row in ticket.get(item_field):
        item = frappe.db.get_value(item_type, row.item_no, ["workflow_state", "current_location"], as_dict=True)
        items.append({"name": row.item_no, "location": item.current_location})
    doc.cancellation_context = json.dumps({
        "version": 1, "effective_time": str(now_datetime()), "reversed": False,
        "principal": flt(ticket.desired_principal), "interest": flt(ticket.interest),
        "net_proceeds": flt(ticket.net_proceeds), "rate": rate, "items": items,
    })


def validate_dependencies(doc, ticket, generated=None):
    start = effective_time(doc)
    names = [ticket.name] + ([generated.name] if generated else [])
    receipts = frappe.get_all("Provisional Receipt", filters={
        "pawn_ticket_type": ticket.doctype, "pawn_ticket_no": ["in", names],
        "docstatus": 1, "name": ["!=", doc.name],
    }, fields=["name", "pawn_ticket_no", "transaction_type", "creation", "amended_from", "cancellation_context"])
    for other in receipts:
        if other.transaction_type not in LOAN_TYPES:
            continue
        if other.pawn_ticket_no != ticket.name or other.transaction_type in RENEWALS + ("Redemption",) or effective_time(other) >= start:
            frappe.throw("Cancel dependent Provisional Receipt {} first.".format(other.name))

    item_field, _, _, child_type = TICKETS[ticket.doctype]
    items = [row.item_no for row in ticket.get(item_field)]
    if not items:
        return
    # Data fields and child-table links are not all covered by Frappe backlink checks.
    rows = frappe.get_all(child_type, filters={"parenttype": ticket.doctype, "item_no": ["in", items]}, pluck="parent")
    if rows:
        later = frappe.db.exists(ticket.doctype, {
            "name": ["in", list(set(rows) - set(names))], "docstatus": 1,
            "modified": [">=", start],
        }) if set(rows) - set(names) else None
        if later:
            frappe.throw("Cancel dependent Pawn Ticket {} first.".format(later))
    transfer_child = "Transfer Items" if ticket.doctype == "Pawn Ticket Non Jewelry" else "Transfer Items J"
    transfers = frappe.get_all(transfer_child, filters={"parenttype": "Transfer Tracker", "item_no": ["in", items]}, pluck="parent")
    if transfers:
        later = frappe.db.exists("Transfer Tracker", {
            "name": ["in", transfers], "docstatus": 1, "modified": [">=", start],
        })
        if later:
            frappe.throw("Cancel dependent Transfer Tracker {} first.".format(later))


def get_generated_ticket(doc, ticket):
    generated = lock_ticket(ticket.doctype, doc.new_pawn_ticket_no)
    chain_names = {row.name for row in receipt_chain(doc)}
    if generated.created_by_pr not in chain_names or generated.old_pawn_ticket != ticket.name:
        frappe.throw("The generated Pawn Ticket does not match this receipt's renewal links.")
    if generated.docstatus != 1 or generated.workflow_state not in ("Active", "Expired", "Returned"):
        frappe.throw("Generated Pawn Ticket {} has already been cancelled or transacted. Reverse its dependent transactions first.".format(generated.name))
    return generated


@dataclass
class CancellationPlan:
    receipt: object
    ticket: object = None
    generated: object = None
    financials: dict = None
    preserve: bool = False


def prepare_cancellation(doc):
    # Use persisted values, even if a client supplies changed amounts while cancelling.
    stored = frappe.get_doc("Provisional Receipt", doc.name, for_update=True)
    if stored.docstatus != 1:
        frappe.throw("Only a submitted Provisional Receipt can be cancelled.")
    validate_cancellation_policy(stored)
    plan = CancellationPlan(stored, preserve=is_payment_replacement(doc))
    if stored.transaction_type not in LOAN_TYPES:
        return plan
    ticket = plan.ticket = lock_ticket(stored.pawn_ticket_type, stored.pawn_ticket_no)
    expected = ("Redeemed",) if stored.transaction_type == "Redemption" else (
        ("Renewed",) if stored.transaction_type in RENEWALS else ("Active", "Expired", "Returned")
    )
    if ticket.docstatus != 1 or ticket.workflow_state not in expected:
        frappe.throw("Pawn Ticket {} is no longer in the expected state. Reverse its dependent transactions first.".format(ticket.name))
    if stored.transaction_type in RENEWALS:
        plan.generated = get_generated_ticket(stored, ticket)
    validate_dependencies(stored, ticket, plan.generated)
    context = cancellation_context(stored)
    if context.get("reversed"):
        frappe.throw("This receipt's loan effects have already been reversed.")
    if stored.transaction_type == "Amortization":
        principal_before = flt(context.get("principal", receipt_chain(stored)[-1].principal_amount))
        if abs(flt(ticket.desired_principal) + flt(stored.additional_amortization) - principal_before) > 0.005:
            frappe.throw("The principal no longer matches this amortization. Reverse later transactions first.")
        if context.get("version") == 1:
            plan.financials = {"desired_principal": principal_before, "interest": context["interest"], "net_proceeds": context["net_proceeds"]}
        else:
            rate = resolve_rate(ticket) if ticket.doctype == "Pawn Ticket Jewelry" else historical_rate(ticket)
            interest = flt(principal_before * rate / 100, 2)
            plan.financials = {"desired_principal": principal_before, "interest": interest, "net_proceeds": flt(principal_before - interest, 2)}
    if stored.transaction_type in RENEWALS + ("Redemption",):
        if not ticket.expiry_date:
            frappe.throw("The original Pawn Ticket must have an expiry date before cancellation.")
        item_field, item_type, _, _ = TICKETS[ticket.doctype]
        locations = {row["name"]: row["location"] for row in context.get("items", [])}
        for row in ticket.get(item_field):
            item = frappe.db.get_value(item_type, row.item_no, ["workflow_state", "current_location"], as_dict=True)
            if item.workflow_state not in ("Pawned", "Collected", "Returned", "Redeemed", "Renewed"):
                frappe.throw("Item {} has a later inventory transaction. Reverse it first.".format(row.item_no))
            if row.item_no in locations and item.current_location != locations[row.item_no]:
                frappe.throw("Item {} has moved since this receipt. Reverse its transfer first.".format(row.item_no))
    return plan


def apply_cancellation(doc, plan):
    if not isinstance(plan, CancellationPlan):
        frappe.throw("Cancellation must be validated before reversing the loan.")
    if plan.preserve:
        return
    ticket = plan.ticket
    if plan.generated:
        # The PR cancellation authorizes cancellation of its otherwise-unused generated PT.
        plan.generated.flags.ignore_permissions = True
        workflow_name = plan.generated.meta.get_workflow()
        if workflow_name:
            workflow = frappe.get_doc("Workflow", workflow_name)
            states = [row.state for row in workflow.states if str(row.doc_status) == "2"]
            plan.generated.set(workflow.workflow_state_field, states[0] if states else "Cancelled")
        else:
            plan.generated.workflow_state = "Cancelled"
        plan.generated.cancel()
    if plan.financials:
        frappe.db.set_value(ticket.doctype, ticket.name, plan.financials)
    if ticket and plan.receipt.transaction_type in RENEWALS + ("Redemption",):
        state = "Expired" if getdate(ticket.expiry_date) <= getdate(today()) else "Active"
        frappe.db.set_value(ticket.doctype, ticket.name, {"workflow_state": state, "change_status_date": today()})
        item_field, item_type, batch_type, _ = TICKETS[ticket.doctype]
        for row in ticket.get(item_field):
            frappe.db.set_value(item_type, row.item_no, "workflow_state", "Collected" if state == "Expired" else "Pawned")
        if ticket.inventory_tracking_no and frappe.db.exists(batch_type, ticket.inventory_tracking_no):
            frappe.db.set_value(batch_type, ticket.inventory_tracking_no, "workflow_state", state)
    context = cancellation_context(plan.receipt)
    context["reversed"] = True
    doc.db_set("cancellation_context", json.dumps(context), update_modified=False)


def validate_payment_values(values, total):
    methods = {
        "Cash": (), "Bank Transfer": (), "GCash": (),
        "Cash & GCash": ("cash", "gcash_amount_payment"),
        "Cash & Bank Transfer": ("cash", "bank_payment"),
        "GCash & Bank Transfer": ("gcash_amount_payment", "bank_payment"),
    }
    method = values.get("payment_method")
    if method not in methods:
        frappe.throw("Select a valid payment method.")
    amounts = [flt(values.get(field)) for field in methods[method]]
    if any(not math.isfinite(amount) or amount < 0 for amount in amounts) or (amounts and abs(sum(amounts) - flt(total)) > 0.005):
        frappe.throw("Payment breakdown does not match total.")
    if "Bank Transfer" in method and values.get("bank") not in ("BPI", "BDO", "East West"):
        frappe.throw("Select a valid bank.")


@frappe.whitelist()
def change_mode_of_payment(name, values):
    values = frappe.parse_json(values)
    if frappe.session.user != "Administrator" and not set(frappe.get_roles()) & {"Area Manager", "Operations Manager", "Support Team"}:
        frappe.throw("You are not allowed to change a Provisional Receipt's mode of payment.", frappe.PermissionError)
    source = frappe.get_doc("Provisional Receipt", name, for_update=True)
    source.check_permission("cancel")
    if source.docstatus != 1:
        frappe.throw("Only a submitted Provisional Receipt can be amended.")
    validate_payment_values(values, source.total)
    source.flags.pr_payment_replacement = _PAYMENT_REPLACEMENT
    # The normal cancellation hook still enforces date/CPR and dependency checks.
    source.cancel()
    replacement = frappe.copy_doc(source)
    replacement.docstatus = 0
    workflow_name = replacement.meta.get_workflow()
    if workflow_name:
        workflow = frappe.get_doc("Workflow", workflow_name)
        replacement.set(workflow.workflow_state_field, workflow.states[0].state)
    replacement.amended_from = source.name
    replacement.flags.pr_payment_replacement = _PAYMENT_REPLACEMENT
    replacement.flags.pr_payment_source = source
    replacement.cancellation_context = source.get("cancellation_context")
    replacement.mode_of_payment = values["payment_method"]
    for field in ("gcash_ref", "bank", "cash", "gcash_amount_payment", "bank_payment"):
        replacement.set(field, values.get(field))
    replacement.insert()
    replacement.submit()
    if source.transaction_type in RENEWALS:
        frappe.db.set_value(source.pawn_ticket_type, source.new_pawn_ticket_no, "created_by_pr", replacement.name)
    return replacement.name
