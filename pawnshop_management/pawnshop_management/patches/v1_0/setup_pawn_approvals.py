"""Idempotent schema/access setup; does not change existing business workflow states."""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

TICKETS = ('Pawn Ticket Jewelry', 'Pawn Ticket Non Jewelry')


def execute():
    from pawnshop_management.operations_access_control.approval_matrix import install_defaults
    install_defaults()
    fields = [
        # Both forms end with amended_from; Jewelry's Appraisers section precedes it.
        # Keep the customer fields in the opening section beneath Branch.
        dict(fieldname='approval_section', label='Transaction Approval', fieldtype='Section Break', insert_after='amended_from'),
        dict(fieldname='approval_status', label='Approval Status', fieldtype='Select',
             options='Draft\nPending Approval\nApproved\nRejected\nReturned for Correction\nWithdrawn',
             default='Draft', read_only=1, no_copy=1, in_list_view=1, in_standard_filter=1, insert_after='approval_section'),
        dict(fieldname='approval_summary', label='Approval Details', fieldtype='HTML', insert_after='approval_status'),
        dict(fieldname='approval_version', fieldtype='Int', label='Approval Version', default='0',
             read_only=1, no_copy=1, hidden=1, insert_after='approval_summary'),
        dict(fieldname='approval_snapshot', fieldtype='Long Text', label='Approval Snapshot',
             read_only=1, no_copy=1, hidden=1, insert_after='approval_version'),
        dict(fieldname='approval_history', fieldtype='Long Text', label='Approval History',
             read_only=1, no_copy=1, hidden=1, insert_after='approval_snapshot'),
    ]
    create_custom_fields({dt: fields for dt in TICKETS}, update=True)
    # Read access enables document-based review. Decision authority is checked in the API.
    from frappe.permissions import add_permission, update_permission_property
    for dt in TICKETS:
        for role in ('Operations Manager', 'Supervisor', 'Chief Executive Officer'):
            if frappe.db.exists('Role', role):
                add_permission(dt, role, 0)
                update_permission_property(dt, role, 0, 'read', 1)
        frappe.db.add_index(dt, ['customers_tracking_no', 'docstatus', 'workflow_state'], 'customer_outstanding')
        frappe.db.add_index(dt, ['customers_tracking_no', 'docstatus', 'approval_status'], 'customer_pending_approval')
    frappe.db.add_index('Agreement to Sell', ['customer_tracker', 'docstatus', 'workflow_state'], 'customer_outstanding')
    frappe.clear_cache()
    setup_workflows()


def setup_workflows():
    """Add the pending state without changing submitted loan lifecycle transitions."""
    if not frappe.db.exists('Workflow State', 'Pending Approval'):
        frappe.get_doc(dict(doctype='Workflow State', workflow_state_name='Pending Approval', style='Warning')).insert(ignore_permissions=True)
    for dt in TICKETS:
        for name in frappe.get_all('Workflow', filters={'document_type': dt, 'is_active': 1}, pluck='name'):
            workflow = frappe.get_doc('Workflow', name)
            if not any(s.state == 'Pending Approval' for s in workflow.states):
                workflow.append('states', dict(state='Pending Approval', doc_status='0', allow_edit='Appraiser'))
            for transition in workflow.transitions:
                if transition.state == 'Draft' and transition.action == 'Submit' and transition.next_state == 'Active' and not transition.condition:
                    transition.next_state = 'Pending Approval'
            if not any(t.state == 'Draft' and t.next_state == 'Active' for t in workflow.transitions):
                workflow.append('transitions', dict(state='Draft', action='Submit', next_state='Active',
                    allowed='Appraiser', allow_self_approval=1,
                    condition='doc.approval_status == "Approved" or doc.created_by_pr'))
            for role in ('Operations Manager', 'Supervisor', 'Chief Executive Officer', 'Appraiser'):
                if not any(t.state == 'Pending Approval' and t.next_state == 'Active' and t.allowed == role for t in workflow.transitions):
                    workflow.append('transitions', dict(state='Pending Approval', action='Submit', next_state='Active',
                        allowed=role, allow_self_approval=1, condition='doc.approval_status == "Approved"'))
            # Printing-error replacements are built and authorized on the server from
            # a submitted loan. These officers need the final workflow transition too.
            for role in ('Operations Manager', 'Supervisor', 'Support Team'):
                if not any(t.state == 'Draft' and t.next_state == 'Active' and t.allowed == role for t in workflow.transitions):
                    workflow.append('transitions', dict(state='Draft', action='Submit', next_state='Active',
                        allowed=role, allow_self_approval=1,
                        condition='doc.approval_status == "Approved" and "replacement_source" in (doc.approval_snapshot or "")'))
            workflow.save(ignore_permissions=True)
            # Align requests already queued by the earlier separate-status implementation.
            for ticket in frappe.get_all(dt, filters={'docstatus': 0, 'workflow_state': 'Draft',
                                                       'approval_status': 'Pending Approval'}, pluck='name'):
                frappe.db.set_value(dt, ticket, 'workflow_state', 'Pending Approval')
    frappe.clear_cache()
