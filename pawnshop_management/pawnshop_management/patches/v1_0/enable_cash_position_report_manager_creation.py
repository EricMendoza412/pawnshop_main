import frappe
from frappe.permissions import add_permission, rights


ROLES = ("Auditor", "Operations Manager")


def execute():
	# Frappe requires document write permission even when the form enables Branch.
	# Select permission lets these roles choose an existing branch in the Link field.
	for doctype, permissions in (
		("Cash Position Report", {"read": 1, "write": 1, "create": 1}),
		("Branch", {"select": 1}),
	):
		if not frappe.db.exists("DocType", doctype):
			continue
		for role in ROLES:
			created = add_permission(doctype, role, 0, next(iter(permissions)))
			name = frappe.db.get_value(
				"Custom DocPerm",
				{"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0},
			)
			# New rules inherit defaults such as Export; grant only what is needed.
			values = dict.fromkeys(rights, 0) if created else {}
			values.update(permissions)
			frappe.db.set_value("Custom DocPerm", name, values, update_modified=False)
		frappe.clear_cache(doctype=doctype)
