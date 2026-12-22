"""Validated settings-backed approval matrix; defaults are installed only on migration."""
import frappe
from .approval_rules import MATRIX, SENIOR, SUPERVISOR, AM, CEO, principal

SETTINGS = 'Pawnshop Management Settings'
CHOICES = {
    'No additional approval': (), SENIOR: (SENIOR,), SUPERVISOR: (SUPERVISOR,),
    AM: (AM,), 'Area Manager, then CEO': (AM, CEO),
}


def parse_rows(rows):
    if not rows:
        raise ValueError('Enter at least one Approval Matrix row.')
    result = []
    expected = 0
    for row in rows:
        if row.get('minimum') is None or row.get('maximum') is None:
            raise ValueError('Enter both From and To amounts in every Approval Matrix row.')
        low = principal(row.get('minimum'), allow_zero=True)
        high = principal(row.get('maximum'), allow_zero=True)
        if low != expected or high < low:
            raise ValueError('Approval Matrix ranges must start at zero and continue without gaps or overlaps, in order.')
        choice = row.get('approval')
        if choice not in CHOICES:
            raise ValueError('Select a supported approval arrangement.')
        result.append((low, high, CHOICES[choice]))
        expected = high + 1
    if result[-1][1] <= 0:
        raise ValueError('The maximum allowed customer balance must be greater than zero.')
    return tuple(result)


def lock_matrix():
    # Stable row exists even before the settings child rows are first installed.
    frappe.db.sql('select name from `tabDocType` where name=%s for update', SETTINGS)


def validate_settings(doc):
    lock_matrix()
    try:
        parse_rows(doc.get('approval_matrix'))
    except ValueError as exc:
        frappe.throw(str(exc))


def get_matrix():
    # Read current committed rows after acquiring the shared settings lock for decisions.
    lock = ' for update' if frappe.flags.pawn_approval_locked else ''
    rows = frappe.db.sql('''select minimum, maximum, approval from `tabPawn Approval Matrix Row`
        where parent=%s and parenttype=%s and parentfield='approval_matrix' order by idx''' + lock,
        (SETTINGS, SETTINGS), as_dict=True)
    try:
        return parse_rows(rows)
    except ValueError as exc:
        frappe.throw('Approval Matrix settings must be corrected before processing tickets: ' + str(exc))


def install_defaults():
    if frappe.db.exists('Pawn Approval Matrix Row', {'parent': SETTINGS, 'parenttype': SETTINGS, 'parentfield': 'approval_matrix'}):
        return
    doc = frappe.get_single(SETTINGS)
    for low, high, roles in MATRIX:
        choice = next(label for label, value in CHOICES.items() if value == roles)
        doc.append('approval_matrix', dict(minimum=low, maximum=high, approval=choice))
    # Seed only this table; avoid modifying unrelated settings or invoking their validations.
    for row in doc.approval_matrix:
        row.db_insert()
    frappe.clear_cache(doctype=SETTINGS)
