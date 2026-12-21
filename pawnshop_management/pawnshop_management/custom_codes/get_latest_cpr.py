import frappe

from pawnshop_management.operations_access_control.branch_review import require_manager_report_branch

@frappe.whitelist()
def get_latest_cpr(branch):
    require_manager_report_branch(branch)
    filters = {
        "branch": branch,
        "docstatus": 1
    }

    if frappe.db.exists('Cash Position Report', filters):
        cpr = frappe.get_last_doc(
            'Cash Position Report',
            filters=filters,
            order_by="date desc, creation desc"
        )
        return cpr.total_cash
