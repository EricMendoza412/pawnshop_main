import frappe

from pawnshop_management.operations_access_control.branch_review import PENDING_REVIEW


def execute():
	# Branch Link fields are installed by custom/branch.json during customization sync.
	frappe.reload_doc("pawnshop_management", "doctype", "vault_cash_position", force=True)
	frappe.db.sql("""
		update `tabVault Cash Position` set reconciliation_status=%s
		where reconciliation_status='Pending Accounting Review'
	""", PENDING_REVIEW)
