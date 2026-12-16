import frappe
from frappe.permissions import add_permission, rights


ROLES = ("Auditor", "Operations Manager")
REPORT = "VC Count Consolidated"


def execute():
	if not frappe.db.exists("Report", REPORT):
		return

	# Preserve existing report roles, including site-specific role overrides.
	_add_report_roles(frappe.get_doc("Report", REPORT))
	custom_role = frappe.db.get_value("Custom Role", {"report": REPORT}, "name")
	if custom_role:
		_add_report_roles(frappe.get_doc("Custom Role", custom_role))

	for role in ROLES:
		created = add_permission("Inventory Count", role, 0, "read")
		name = frappe.db.get_value(
			"Custom DocPerm",
			{"parent": "Inventory Count", "role": role, "permlevel": 0, "if_owner": 0},
		)
		values = dict.fromkeys(rights, 0) if created else {}
		values.update({"read": 1, "report": 1})
		frappe.db.set_value("Custom DocPerm", name, values, update_modified=False)

	frappe.clear_cache(doctype="Inventory Count")
	frappe.cache().delete_value("report_list")
	frappe.cache().delete_value("bootinfo")


def _add_report_roles(doc):
	existing = {row.role for row in doc.roles}
	for role in ROLES:
		if role not in existing:
			# Insert only missing child rows without exporting a standard Report.
			doc.append("roles", {"role": role}).db_insert()
	frappe.clear_document_cache(doc.doctype, doc.name)
