"""Server-authoritative balances and document Actions for pawn-ticket approvals.

Customer row locks serialize requests/finalization across both ticket types. Approval
fields are protected against ordinary document writes; the action API alone writes them.
"""
import json
from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from pawnshop_management.operations_access_control.approval_rules import (
    AM, CEO, SENIOR, SUPERVISOR, PENDING, principal, required_roles, remaining_roles,
)

from pawnshop_management.operations_access_control.approval_matrix import get_matrix, lock_matrix

TICKETS = ('Pawn Ticket Jewelry', 'Pawn Ticket Non Jewelry')
ATS = 'Agreement to Sell'
TYPES = TICKETS + (ATS,)
FIELDS = ('approval_status', 'approval_version', 'approval_snapshot', 'approval_history')
MODULE = 'pawnshop_management.operations_access_control.pawn_approvals.'


def encode(value):
    return json.dumps(value, sort_keys=True, default=str, separators=(',', ':'))


def decode(value, default):
    return json.loads(value) if value else default


def customer_of(doc):
    return doc.get('customer_tracker' if doc.doctype == ATS else 'customers_tracking_no')


def amount_of(doc):
    return doc.get('total_value' if doc.doctype == ATS else 'desired_principal') or 0


def require_type(doctype):
    if doctype not in TYPES:
        frappe.throw(_('Unsupported document type.'), frappe.PermissionError)


def amount(value, allow_zero=False):
    try:
        return principal(value, allow_zero)
    except ValueError as exc:
        frappe.throw(str(exc))


def requirements(value):
    try:
        return required_roles(value, get_matrix())
    except ValueError as exc:
        frappe.throw(str(exc))


def lock_customer(customer):
    lock_matrix()
    if not customer or not frappe.db.sql('select name from `tabCustomer` where name=%s for update', customer):
        frappe.throw(_('Select a valid customer first.'))
    frappe.flags.pawn_approval_locked = True


def load_ticket(doctype, name, lock=False):
    require_type(doctype)
    doc = frappe.get_doc(doctype, name)
    doc.check_permission('read')
    if lock:
        lock_customer(customer_of(doc))
        # Reload after taking the shared customer lock: another request may have changed.
        frappe.db.sql('select name from `tab{}` where name=%s for update'.format(doctype), name)
        fresh = frappe.get_doc(doctype, name, for_update=True)
        if customer_of(fresh) != customer_of(doc):
            frappe.throw(_('Customer changed. Reload the document and try again.'))
        fresh.check_permission('read')
        return fresh
    return doc


def material(doc):
    """Snapshot persisted transaction inputs, including appraisal child rows."""
    ignored = {'name', 'owner', 'creation', 'modified', 'modified_by', 'docstatus',
               'idx', 'parent', 'parenttype', 'parentfield', 'doctype', 'workflow_state',
               'amended_from', 'approval_section', 'approval_summary'}
    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()
                    if k not in ignored and not k.startswith('_') and not k.startswith('approval_')}
        if isinstance(value, list):
            return [clean(row) for row in value]
        return value
    return encode(clean(doc.as_dict()))


def balances(doc, proposed=None):
    """Aggregate only eligible submitted balances; reserve outstanding requests separately."""
    customer = customer_of(doc)
    if not customer:
        frappe.throw(_('Select a customer first.'))
    rows = []
    other_pending = Decimal(0)
    current_included = False
    for dt in TYPES:
        field = 'customer_tracker' if dt == ATS else 'customers_tracking_no'
        value = 'total_value' if dt == ATS else 'desired_principal'
        states = ('Active',) if dt == ATS else ('Active', 'Expired')
        records = frappe.db.sql('''select name, `{value}` as amount from `tab{dt}`
            where `{field}`=%s and docstatus=1 and workflow_state in %s {lock}'''.format(
                dt=dt, field=field, value=value, lock='for update' if frappe.flags.pawn_approval_locked else ''), (customer, states), as_dict=True)
        total = sum((Decimal(str(r.amount or 0)) for r in records), Decimal(0))
        rows.append({'document_type': dt, 'amount': float(total)})
        if dt == doc.doctype and any(r.name == doc.name for r in records):
            current_included = True
        if dt in TICKETS:
            pending = frappe.db.sql('''select name, desired_principal from `tab{}`
                where customers_tracking_no=%s and docstatus=0 and approval_status in %s {}'''.format(dt, 'for update' if frappe.flags.pawn_approval_locked else ''),
                (customer, PENDING), as_dict=True)
            other_pending += sum((Decimal(str(r.desired_principal or 0)) for r in pending
                                  if not (dt == doc.doctype and r.name == doc.name)), Decimal(0))
    existing = sum(Decimal(str(r['amount'])) for r in rows)
    proposed = Decimal(str(amount_of(doc) if proposed is None else proposed))
    persisted_final = doc.docstatus and doc.name and frappe.db.get_value(doc.doctype, doc.name, 'docstatus')
    projected = existing + other_pending + (0 if current_included or persisted_final else proposed)
    matrix = get_matrix() if doc.doctype in TICKETS else ()
    required, blocked = [], None
    if doc.doctype in TICKETS:
        try:
            principal(proposed, allow_zero=True)
            required = required_roles(projected, matrix)
        except ValueError as exc:
            blocked = str(exc)
    return {'customer': customer, 'rows': rows, 'outstanding': float(existing),
            'other_pending': float(other_pending), 'principal': float(proposed),
            'projected': float(projected), 'required': required, 'blocked': blocked,
            'current_included': current_included, 'approval_applicable': doc.doctype in TICKETS,
            'matrix': matrix}


def renewal_source(doc):
    """Only a genuine submitted PR renewal may skip NEW-loan approval."""
    if not doc.get('created_by_pr'):
        return None
    pr = frappe.get_doc('Provisional Receipt', doc.created_by_pr)
    old = frappe.get_doc(doc.doctype, pr.pawn_ticket_no)
    if (pr.docstatus != 1 or pr.transaction_type not in ('Renewal', 'Renewal w/ Amortization')
            or pr.pawn_ticket_type != doc.doctype or not renewal_number_matches(doc, pr.new_pawn_ticket_no)
            or doc.old_pawn_ticket != old.name or old.docstatus != 1
            or old.branch != doc.branch or pr.branch != doc.branch
            or customer_of(old) != customer_of(doc)
            or old.inventory_tracking_no != doc.inventory_tracking_no
            or Decimal(str(amount_of(doc))) > Decimal(str(amount_of(old)))):
        frappe.throw(_('Invalid renewal link; a new loan cannot bypass approval.'))
    return old


def renewal_number_matches(doc, receipt_number):
    """Follow verified cancelled predecessors when a renewal ticket is amended."""
    current = doc
    seen = {doc.name}
    numbers = {doc.get('pawn_ticket')}
    while current.get('amended_from'):
        name = current.amended_from
        if name in seen:
            return False
        seen.add(name)
        parent = frappe.get_doc(doc.doctype, name)
        if (parent.docstatus != 2 or parent.branch != doc.branch
                or customer_of(parent) != customer_of(doc)
                or parent.inventory_tracking_no != doc.inventory_tracking_no
                or parent.get('created_by_pr') != doc.get('created_by_pr')
                or parent.get('old_pawn_ticket') != doc.get('old_pawn_ticket')
                or Decimal(str(amount_of(current))) > Decimal(str(amount_of(parent)))):
            return False
        current = parent
        numbers.update((parent.name, parent.get('pawn_ticket')))
    # Accept the receipt's original ticket number or a verified intermediate amendment.
    return bool(receipt_number) and receipt_number in numbers


def branch_officers(doc, lock=False):
    return frappe.db.get_value('Branch', doc.branch, ['supervisor', 'operations_manager'],
                               as_dict=True, for_update=lock) or frappe._dict()


def eligible_requirement(doc, required, mode=None, lock=False):
    user = frappe.session.user
    if user in ('Guest', 'Administrator') or not frappe.db.get_value('User', user, 'enabled'):
        return None
    roles = set(frappe.get_roles(user))
    officers = branch_officers(doc, lock)
    history = decode(doc.get('approval_history'), [])
    prior = [d for d in history if d.get('version') == cint(doc.get('approval_version'))
             and d.get('decision') == 'Approved']
    if any(d.get('user') == user for d in prior):
        return None
    left = remaining_roles(required, history, cint(doc.get('approval_version')))
    if not left:
        return None
    need = left[0]  # AM first, CEO second.
    manager = officers.get('operations_manager') == user and 'Operations Manager' in roles
    supervisor = officers.get('supervisor') == user and 'Supervisor' in roles
    if need == CEO:
        return CEO if 'Chief Executive Officer' in roles else None
    if manager:
        return need  # AM may cover a supervisor's absence / a lower limit.
    if need == AM:
        return None
    if mode == 'Remote':
        return None
    # Branch workstation enforces physical approval for lower-level officers.
    from pawnshop_management.operations_access_control.access_control import get_branch_from_request_ip
    local = get_branch_from_request_ip() == doc.branch
    if supervisor and local:
        return need
    profile = frappe.db.get_value('User', user, 'role_profile_name')
    if need == SENIOR and local and ('Senior Appraiser' in roles or profile == 'Senior Appraiser'):
        return need
    return None


def write_state(doc, status, snapshot=None, history=None, version=None):
    values = {'approval_status': status}
    if status == 'Pending Approval':
        values['workflow_state'] = 'Pending Approval'
    elif status in ('Withdrawn', 'Rejected', 'Returned for Correction'):
        values['workflow_state'] = 'Draft'
    if snapshot is not None:
        values['approval_snapshot'] = encode(snapshot)
    if history is not None:
        values['approval_history'] = encode(history)
    if version is not None:
        values['approval_version'] = version
    frappe.db.set_value(doc.doctype, doc.name, values)
    doc.update(values)


def context(doc):
    info = balances(doc)
    snapshot = decode(doc.get('approval_snapshot'), {})
    status = doc.get('approval_status') or 'Draft'
    history = decode(doc.get('approval_history'), [])
    required = snapshot.get('required', info['required'])
    can_write = doc.has_permission('write') and doc.docstatus == 0
    is_pending = status == 'Pending Approval' and doc.docstatus == 0
    return {'balances': info, 'review_token': encode(info), 'modified': str(doc.modified),
            'calculated_at': str(now_datetime()), 'status': status,
            'history': history, 'version': cint(doc.get('approval_version')),
            'remaining': remaining_roles(required, history, cint(doc.get('approval_version'))),
            'snapshot': snapshot.get('balances'),
            'can_request': can_write and doc.doctype in TICKETS and status not in PENDING,
            'can_withdraw': can_write and status in PENDING,
            'can_decide': bool(is_pending and eligible_requirement(doc, required)),
            'can_approve_remote': bool(is_pending and eligible_requirement(doc, required, 'Remote'))}


@frappe.whitelist()
def get_context(doctype, name):
    return context(load_ticket(doctype, name))


@frappe.whitelist()
def preview(doctype, customer, proposed=0, name=None, branch=None):
    require_type(doctype)
    if name:
        doc = load_ticket(doctype, name)
        if customer != customer_of(doc) or float(proposed or 0) != float(amount_of(doc)):
            doc.check_permission('write')
        if doc.docstatus and customer != customer_of(doc):
            frappe.throw(_('Reload the document to view its customer balances.'))
    else:
        doc = frappe.new_doc(doctype)
        doc.check_permission('create')
        frappe.get_doc('Customer', customer).check_permission('read')
    doc.set('customer_tracker' if doctype == ATS else 'customers_tracking_no', customer)
    result = balances(doc, amount(proposed, allow_zero=True) if doctype in TICKETS else proposed)
    result['calculated_at'] = str(now_datetime())
    return result


@frappe.whitelist()
def act(doctype, name, action, modified, review_token=None, mode=None, remarks=None):
    frappe.db.savepoint('pawn_approval_action')
    try:
        return _act(doctype, name, action, modified, review_token, mode, remarks)
    except Exception:
        frappe.db.rollback(save_point='pawn_approval_action')
        raise


def _act(doctype, name, action, modified, review_token=None, mode=None, remarks=None):
    if doctype not in TICKETS:
        frappe.throw(_('Agreement to Sell has no electronic approval workflow.'))
    if getattr(frappe.local, 'request', None) and frappe.request.method != 'POST':
        frappe.throw(_('Use POST for approval actions.'), frappe.PermissionError)
    doc = load_ticket(doctype, name, lock=True)
    if doc.docstatus != 0 or str(doc.modified) != str(modified):
        frappe.throw(_('Document changed. Reload and review it again.'))
    if renewal_source(doc):
        frappe.throw(_('Renewal tickets do not use new-loan approvals.'))
    if action not in ('Request Approval', 'Approve', 'Reject', 'Return for Correction', 'Withdraw'):
        frappe.throw(_('Invalid approval action.'))
    status = doc.get('approval_status') or 'Draft'
    history = decode(doc.get('approval_history'), [])
    version = cint(doc.get('approval_version'))
    info = balances(doc)
    if action in ('Request Approval', 'Approve'):
        amount(amount_of(doc))
        if info['blocked']:
            frappe.throw(info['blocked'])
        if review_token != encode(info):
            return {'review_required': True, 'context': context(doc)}
    if action == 'Request Approval':
        doc.check_permission('write')
        if status in PENDING:
            frappe.throw(_('Withdraw the current request before requesting approval again.'))
        version += 1
        snapshot = {'material': material(doc), 'balances': info, 'required': info['required'],
                    'evidence': frappe.get_all('File', filters={'attached_to_doctype': doc.doctype, 'attached_to_name': doc.name},
                                              fields=['name', 'file_name', 'file_url', 'is_private', 'modified'])}
        history.append({'version': version, 'decision': 'Requested', 'user': frappe.session.user,
                        'time': str(now_datetime()), 'balances': info, 'evidence': snapshot['evidence']})
        write_state(doc, 'Pending Approval' if info['required'] else 'Approved', snapshot, history, version)
    elif action == 'Withdraw':
        doc.check_permission('write')
        if status not in PENDING:
            frappe.throw(_('There is no pending request to withdraw.'))
        history.append({'version': version, 'decision': 'Withdrawn', 'user': frappe.session.user,
                        'time': str(now_datetime()), 'remarks': remarks})
        write_state(doc, 'Withdrawn', history=history)
    else:
        if status != 'Pending Approval':
            frappe.throw(_('This request is not pending approval.'))
        snapshot = decode(doc.get('approval_snapshot'), {})
        if snapshot.get('material') != material(doc):
            frappe.throw(_('Transaction details changed. Withdraw and request approval again.'))
        need = eligible_requirement(doc, snapshot.get('required', []), lock=True)
        if not need:
            frappe.throw(_('You are not authorized for the outstanding approval.'), frappe.PermissionError)
        if action != 'Approve' and not (remarks or '').strip():
            frappe.throw(_('Enter a reason.'))
        if action == 'Approve' and info['required'] != snapshot['required']:
            # Preserve history but require a fresh version for a changed authority band.
            history.append({'version': version, 'decision': 'Returned for Correction',
                            'user': frappe.session.user, 'time': str(now_datetime()),
                            'remarks': 'Required approval level changed; request approval again.'})
            write_state(doc, 'Returned for Correction', history=history)
            return {'context': context(doc), 'message': 'Approval level changed. Request approval again.'}
        if action == 'Approve' and any(d.get('decision') == 'Approved' and d.get('version') == version
                                      and info['projected'] > d.get('balances', {}).get('projected', 0)
                                      for d in history):
            frappe.throw(_('Exposure increased after the first approval. Withdraw and request both approvals again.'))
        decision = {'Approve': 'Approved', 'Reject': 'Rejected',
                    'Return for Correction': 'Returned for Correction'}[action]
        history.append({'version': version, 'requirement': need, 'decision': decision,
                        'user': frappe.session.user, 'time': str(now_datetime()),
                        'remarks': remarks, 'balances': info, 'branch_officers': dict(branch_officers(doc))})
        new_status = decision
        if decision == 'Approved' and remaining_roles(snapshot['required'], history, version):
            new_status = 'Pending Approval'
        write_state(doc, new_status, history=history)
        if new_status == 'Approved':
            finalize(doc)
    return {'context': context(doc)}


def validate(doc, method=None):
    if doc.doctype not in TICKETS:
        return
    old = doc.get_doc_before_save()
    if doc.get('workflow_state') == 'Pending Approval' and doc.get('approval_status') != 'Pending Approval':
        frappe.throw(_('Use Submit to enter Pending Approval.'))
    # Serialize ordinary edits with request/decision actions as well as submission.
    if old:
        for customer in sorted(set(filter(None, (customer_of(old), customer_of(doc))))):
            lock_customer(customer)
        row = frappe.db.sql('select modified from `tab{}` where name=%s for update'.format(doc.doctype), doc.name)
        if row and str(row[0][0]) != str(old.modified):
            frappe.throw(_('Document changed. Reload before saving.'), frappe.TimestampMismatchError)
    if old:
        for field in FIELDS:
            if (doc.get(field) or '') != (old.get(field) or ''):
                frappe.throw(_('Approval fields can only be changed through approval Actions.'), frappe.PermissionError)
        if old.docstatus == 0 and old.get('approval_status') in PENDING:
            if material(doc) != material(old):
                frappe.throw(_('Withdraw this approval request before changing transaction details.'))
    elif any(doc.get(f) for f in FIELDS if f != 'approval_status') or doc.get('approval_status') not in (None, '', 'Draft'):
        frappe.throw(_('New tickets must start with Draft approval status.'), frappe.PermissionError)
    if doc.docstatus == 0:
        amount(amount_of(doc), allow_zero=True)
    if (doc.is_new() and frappe.session.user != 'Administrator'
            and 'Operations Manager' in frappe.get_roles()
            and not is_printing_replacement(doc) and not renewal_source(doc)):
        frappe.throw(_('Area/Operations Managers cannot initiate new sangla transactions.'), frappe.PermissionError)


def before_submit(doc, method=None):
    lock_customer(customer_of(doc))
    if doc.doctype == ATS:
        return  # Serialize balance changes, but never impose approval/amount limits on ATS.
    if is_printing_replacement(doc) or renewal_source(doc):
        return
    amount(amount_of(doc))
    info = balances(doc)
    required = requirements(info['projected'])
    status = doc.get('approval_status') or 'Draft'
    if status in ('Rejected', 'Returned for Correction', 'Withdrawn'):
        frappe.throw(_('Request approval again before submitting this ticket.'))
    if required:
        snap = decode(doc.get('approval_snapshot'), {})
        history = decode(doc.get('approval_history'), [])
        version = cint(doc.get('approval_version'))
        valid = [d for d in history if d.get('version') == version and d.get('decision') == 'Approved']
        if (status != 'Approved' or snap.get('material') != material(doc)
                or snap.get('required') != required
                or remaining_roles(required, history, version)
                or any(info['projected'] > d['balances']['projected'] for d in valid)):
            frappe.throw(_('Required approvals are incomplete or out of date. Request approval before submitting.'))
    elif status == 'Pending Approval':
        frappe.throw(_('Complete or withdraw the pending request before submitting.'))


def before_print(doc, method=None, *args, **kwargs):
    # Print endpoints may accept client-supplied doc JSON; use the persisted state.
    if not doc.name or not frappe.db.exists(doc.doctype, doc.name):
        frappe.throw(_('Save and finalize the pawn ticket before printing.'))
    stored = frappe.get_doc(doc.doctype, doc.name)
    stored.check_permission('print')
    if stored.docstatus != 1 or stored.get('approval_status') in ('Pending Approval', 'Rejected'):
        frappe.throw(_('Finalize the pawn ticket before printing.'))
    if doc.docstatus != stored.docstatus or material(doc) != material(stored):
        frappe.throw(_('Reload the saved pawn ticket before printing.'))


def lock_receipt_customer(doc, method=None):
    if doc.get('pawn_ticket_type') in TICKETS and doc.get('pawn_ticket_no'):
        ticket = frappe.get_doc(doc.pawn_ticket_type, doc.pawn_ticket_no)
        lock_customer(customer_of(ticket))


def has_permission(doc, ptype=None, user=None):
    user = user or frappe.session.user
    roles = set(frappe.get_roles(user))
    if ptype == 'create' and user != 'Administrator' and 'Operations Manager' in roles:
        return False
    # Do not broaden other permissions; manager decisions use the dedicated action API.
    if ptype in (None, 'read') and 'Operations Manager' in roles and 'Chief Executive Officer' not in roles and user != 'Administrator':
        return frappe.db.get_value('Branch', doc.branch, 'operations_manager') == user
    return None


def manager_list_condition(user=None):
    user = user or frappe.session.user
    roles = set(frappe.get_roles(user))
    if 'Operations Manager' in roles and 'Chief Executive Officer' not in roles and user != 'Administrator':
        return "branch in (select name from `tabBranch` where operations_manager={})".format(frappe.db.escape(user))
    return None


def lock_document_customer(doc, method=None):
    lock_customer(customer_of(doc))


def finalize(doc):
    """Final decision and normal submission share the request transaction."""
    fresh = frappe.get_doc(doc.doctype, doc.name, for_update=True)
    fresh.workflow_state = 'Active'
    # Decision authority was checked by act; approvers need not have general write access.
    fresh.flags.ignore_permissions = True
    fresh.submit()
    doc.update(fresh.as_dict())


@frappe.whitelist()
def apply_workflow(doc, action):
    """Route the standard Draft Submit action through the approval service."""
    from frappe.model.workflow import apply_workflow as original, get_transitions
    data = frappe.parse_json(doc)
    if data.get('doctype') not in TICKETS or action != 'Submit':
        return original(doc, action)
    current = load_ticket(data['doctype'], data['name'], lock=True)
    if current.docstatus != 0 or current.workflow_state != 'Draft':
        return original(doc, action)
    if str(data.get('modified')) != str(current.modified) or material(frappe.get_doc(data)) != material(current):
        frappe.throw(_('Document changed. Save and reload before submitting.'))
    if not any(t.action == 'Submit' for t in get_transitions(current)):
        frappe.throw(_('You cannot submit this ticket.'), frappe.PermissionError)
    if renewal_source(current):
        return original(doc, action)
    ctx = context(current)
    act(current.doctype, current.name, 'Request Approval', ctx['modified'], ctx['review_token'])
    current = frappe.get_doc(current.doctype, current.name, for_update=True)
    if current.approval_status == 'Approved':
        finalize(current)
    current.add_comment('Workflow', current.workflow_state)
    return current


@frappe.whitelist()
def approval_matrix():
    return [{'minimum': low, 'maximum': high, 'approvers': list(roles)} for low, high, roles in get_matrix()]


def is_printing_replacement(doc):
    # Only the server replacement builder can install this exact Python object.
    # A document field, flags value or client-supplied source link cannot grant the exemption.
    return getattr(frappe.local, 'paper_replacement_doc', None) is doc
