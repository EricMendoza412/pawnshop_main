"""Allow Accounting Analysts to read VC Turnover List without custody duties."""

import frappe
from frappe.permissions import add_permission, rights


ROLE = "Accounting Analyst"
REPORT = "VC Turnover List"
PERMISSIONS = {
	"Pawn Ticket Jewelry": {"read": 1, "report": 1},
	"Jewelry Items": {"read": 1},
}


def execute():
	if not frappe.db.exists("Report", REPORT):
		return

	_allow_role(frappe.get_doc("Report", REPORT))
	custom_role = frappe.db.get_value("Custom Role", {"report": REPORT}, "name")
	if custom_role:
		_allow_role(frappe.get_doc("Custom Role", custom_role))

	for doctype, permissions in PERMISSIONS.items():
		created = add_permission(doctype, ROLE, 0, "read")
		name = frappe.db.get_value("Custom DocPerm", {
			"parent": doctype, "role": ROLE, "permlevel": 0, "if_owner": 0,
		})
		values = dict.fromkeys(rights, 0) if created else {}
		values.update(permissions)
		frappe.db.set_value("Custom DocPerm", name, values, update_modified=False)
		frappe.clear_cache(doctype=doctype)

	frappe.cache().delete_value("report_list")
	frappe.cache().delete_value("bootinfo")


def _allow_role(doc):
	# An empty allowlist already permits every role. Keep existing access intact.
	if doc.roles and ROLE not in {row.role for row in doc.roles}:
		doc.append("roles", {"role": ROLE}).db_insert()
		frappe.clear_document_cache(doc.doctype, doc.name)
