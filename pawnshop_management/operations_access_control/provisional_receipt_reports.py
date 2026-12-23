"""Branch scope for manager receipt analytics and its document drill-through."""

import frappe
from frappe import _


def unrestricted(user, roles):
	return user == "Administrator" or {
		"Operations Manager", "Chief Executive Officer"
	}.issubset(roles)


def get_authorized_branches():
	user = frappe.session.user
	roles = set(frappe.get_roles(user))
	if user != "Administrator" and "Operations Manager" not in roles:
		frappe.throw(_("Only Operations Managers can access this report."), frappe.PermissionError)
	all_branches = unrestricted(user, roles)
	branches = frappe.get_all(
		"Branch", filters={} if all_branches else {"operations_manager": user},
		pluck="name", order_by="name",
	)
	return branches, all_branches


def manager_list_condition(user=None):
	user = user or frappe.session.user
	roles = set(frappe.get_roles(user))
	if unrestricted(user, roles):
		return ""
	if "Operations Manager" in roles:
		return (
			"`tabProvisional Receipt`.branch in "
			"(select name from `tabBranch` where operations_manager={})"
		).format(frappe.db.escape(user))
	return None


def has_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	roles = set(frappe.get_roles(user))
	if (ptype in (None, "read", "report", "export", "print", "email")
		and "Operations Manager" in roles and not unrestricted(user, roles)):
		if frappe.db.get_value("Branch", doc.branch, "operations_manager") != user:
			return False
	# Keep the normal role/document permissions, including write restrictions.
	return None
