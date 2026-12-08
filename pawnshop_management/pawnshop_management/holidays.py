"""Branch scope validation for Holiday List child rows."""
import frappe
from frappe import _
from frappe.utils import cint


def validate_holiday_branches(doc, method=None):
    for row in doc.get("holidays") or []:
        if cint(row.get("apply_to_all_branches")):
            row.branch = None
        elif not row.get("branch"):
            frappe.throw(_("Holiday row {0}: select a Branch or tick Apply to All Branches.").format(row.idx))
