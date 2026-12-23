"""Install manager analytics without replacing existing Home content or rights."""

import frappe
from frappe.permissions import add_permission, rights


REPORT = "Provisional Receipt Analytics"


def execute():
	frappe.reload_doc("pawnshop_management", "report", "provisional_receipt_analytics", force=True)
	created = add_permission("Provisional Receipt", "Operations Manager", 0, "read")
	name = frappe.db.get_value("Custom DocPerm", {
		"parent": "Provisional Receipt", "role": "Operations Manager", "permlevel": 0, "if_owner": 0,
	})
	values = dict.fromkeys(rights, 0) if created else {}
	values.update({"read": 1, "report": 1, "export": 1})
	frappe.db.set_value("Custom DocPerm", name, values, update_modified=False)
	frappe.db.add_index("Provisional Receipt", ["branch", "docstatus", "date_issued", "transaction_type"],
		"pr_manager_analytics")
	for name in frappe.get_all("Workspace", or_filters={"name": "Home", "extends": "Home"}, pluck="name"):
		sync_home(frappe.get_doc("Workspace", name))
	frappe.clear_cache(doctype="Provisional Receipt")
	frappe.clear_cache()


def sync_home(workspace):
	changed = False
	if not any(row.type == "Report" and row.link_to == REPORT for row in workspace.shortcuts):
		workspace.append("shortcuts", {"type": "Report", "label": REPORT, "link_to": REPORT, "color": "Blue"})
		changed = True
	if not any(row.link_type == "Report" and row.link_to == REPORT for row in workspace.links):
		card = next((index for index, row in enumerate(workspace.links)
			if row.type == "Card Break" and row.label == "Operations Reports"), None)
		if card is None:
			workspace.append("links", {"type": "Card Break", "label": "Operations Reports"})
			card = len(workspace.links) - 1
		row = workspace.append("links", {"type": "Link", "label": REPORT, "link_to": REPORT,
			"link_type": "Report", "is_query_report": 1})
		workspace.links.remove(row)
		workspace.links.insert(card + 1, row)
		for index, link in enumerate(workspace.links, 1):
			link.idx = index
		changed = True
	if changed:
		# Home belongs to ERPNext. Do not export its JSON into another app even
		# when this idempotent installer is invoked outside the patch runner.
		in_patch = frappe.flags.in_patch
		try:
			frappe.flags.in_patch = True
			workspace.save(ignore_permissions=True)
		finally:
			frappe.flags.in_patch = in_patch
