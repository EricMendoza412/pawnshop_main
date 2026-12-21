"""Branch assignments for cash discrepancy approval and manager report selection."""

import frappe
from frappe import _

from pawnshop_management.operations_access_control.access_control import is_system_manager


APPROVER_FIELDS = {"operations_manager": "Operations Manager", "supervisor": "Supervisor"}
PENDING_REVIEW = "Pending Review"


def validate_branch_approvers(doc, method=None):
	previous = doc.get_doc_before_save()
	for field, role in APPROVER_FIELDS.items():
		user = doc.get(field)
		if (user or None) == ((previous and previous.get(field)) or None):
			continue
		if not is_system_manager(frappe.session.user):
			frappe.throw(_("Only a System Manager can change branch approvers."), frappe.PermissionError)
		if user and (user in ("Administrator", "Guest")
			or not frappe.db.get_value("User", user, "enabled")
			or role not in frappe.get_roles(user)):
			frappe.throw(_("Select an active user with the {0} role.").format(role))


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def approver_query(doctype, txt, searchfield, start, page_len, filters):
	role = (filters or {}).get("role")
	if not is_system_manager(frappe.session.user) or role not in APPROVER_FIELDS.values():
		return []
	return frappe.db.sql("""
		select distinct u.name, u.full_name
		from `tabUser` u join `tabHas Role` r on r.parent=u.name and r.parenttype='User'
		where u.enabled=1 and u.name not in ('Administrator', 'Guest') and r.role=%s
		and (u.name like %s or u.full_name like %s)
		order by u.full_name, u.name limit %s offset %s
	""", (role, "%" + txt + "%", "%" + txt + "%", page_len, start))


def can_approve_discrepancy(position, for_update=False):
	user = frappe.session.user
	if position.docstatus != 1 or position.reconciliation_status != PENDING_REVIEW:
		return False
	# Only the built-in Administrator may review any branch, including its own submissions.
	if user == "Administrator":
		return True
	# before_submit records the actual submitter, which may differ from the draft owner.
	if not position.vault_custodian or user == position.vault_custodian:
		return False
	roles = frappe.get_roles(user)
	assignments = frappe.db.get_value(
		"Branch", position.branch, list(APPROVER_FIELDS), as_dict=True, for_update=for_update
	)
	return bool(assignments and any(
		role in roles and assignments.get(field) == user for field, role in APPROVER_FIELDS.items()
	) and frappe.db.get_value("User", user, "enabled"))


def manager_report_branches(user, roles):
	"""None means this manager restriction does not apply. An empty list denies access."""
	if (user == "Administrator" or "Operations Manager" not in roles
		or "Auditor" in roles or "Chief Executive Officer" in roles):
		return None
	return frappe.get_all("Branch", filters={"operations_manager": user}, pluck="name", order_by="name")


def manager_branch_selection(branch, branches, workstation):
	if not branches:
		frappe.throw(_("No branches are assigned to you. Contact your administrator."), frappe.PermissionError)
	if branch and (not isinstance(branch, str) or branch not in branches):
		frappe.throw(_("Select a branch assigned to you."), frappe.PermissionError)
	if branch:
		return branch
	if len(branches) == 1:
		return branches[0]
	return workstation if workstation in branches else None


def require_manager_report_branch(branch):
	user = frappe.session.user
	branches = manager_report_branches(user, frappe.get_roles(user))
	if branches is not None and (not isinstance(branch, str) or branch not in branches):
		frappe.throw(_("Select a branch assigned to you."), frappe.PermissionError)
